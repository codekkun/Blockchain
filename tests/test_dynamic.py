"""Counter, time-window and replication checks for the feedback experiment."""
import ast
import csv
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "experiments"))
import analyze_dynamic as analysis
import dynamic
import feedback
import plot_dynamic
import run
from audit import read


class FeedbackTests(unittest.TestCase):
    def test_original_policy_parity_and_only_direct_growth_differs(self):
        tree = ast.parse((run.ROOT / "fabric22/adaptive2.py").read_text(encoding="utf8"))
        choose = next(f for f in tree.body if isinstance(f, ast.FunctionDef) and f.name == "choose")
        scope = {}
        exec(compile(ast.Module(body=[choose], type_ignores=[]), "choose", "exec"),scope)
        for rate in [100,124,125,150,175,200,250,350]:
            for count in (10,20,30,40,50):
                for q in (0,4,5,10,19,20,21,30,31,45,600):
                    old = scope["choose"]("feedback",rate,count,q)
                    self.assertEqual(feedback.target("Feedback",count,rate,q),old)
                    self.assertEqual(feedback.target("V1",count,rate,q),50 if old>count else old)

    def test_confirmation_cooldown_and_no_overlapping_switch(self):
        c = feedback.Controller("V1",0)
        self.assertFalse(c.observe(4000,240,40,False)["change"])
        self.assertFalse(c.observe(4500,240,40,False)["change"])
        self.assertTrue(c.observe(5000,240,40,False)["change"])
        self.assertFalse(c.observe(10000,100,1,True)["change"])
        c.current = 50
        self.assertFalse(c.observe(10500,100,1,False)["change"])
        self.assertTrue(c.observe(11000,100,1,False)["change"])

    def test_ignore_future_and_incomplete_counters(self):
        samples = [(0,0,0),(2000,50,42),(2500,60,55),(3000,10000,5)]
        streams = [samples]*10
        pairs = feedback.snapshot(streams,2500)
        self.assertEqual(feedback.metrics(streams,pairs,2500),(240.,50))
        self.assertIsNone(feedback.snapshot(streams,1999))
        self.assertIsNone(feedback.snapshot(streams,5000))
        with self.assertRaises(ValueError):
            feedback.metrics(streams,[[0,3]]*10,2500)
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"samples"
            path.write_bytes(b"0,0,0\n2000,50,42\n2500,60,")
            self.assertEqual(feedback.read_samples(path),samples[:2])

    def test_schedule(self):
        total = 0
        seeds = set()
        for rep in range(1,4):
            plan = dynamic.plan_for(rep,20261218)
            self.assertEqual(len(plan),10)
            for name in ("long","burst"):
                group = [t for t in plan if t["scenario"]==name]
                self.assertEqual({t["policy"] for t in group},set(dynamic.POLICIES))
                self.assertEqual(len({t["seed"] for t in group}),1)
                self.assertNotIn(group[0]["seed"],seeds)
                seeds.add(group[0]["seed"])
                for t in group:
                    self.assertEqual(t["timeout"],"4s")
                    self.assertNotIn("switches",t)
                    stages = analysis.windows(t,0)
                    self.assertEqual(stages[0][0],15000)
                    self.assertEqual(stages[-1][1],195000)
                    self.assertEqual(sum(b-a for a,b,r in stages if r==250),60000)
                    self.assertEqual(sum(r==250 for _,_,r in stages),1 if name=="long" else 4)
                    n = run.spec(t)["test"]["rounds"][0]["txNumber"]
                    self.assertEqual(n,28500)
                    total += n
        self.assertEqual(total,855000)

    def test_deadline_cohort_includes_valid_timeouts_not_invalid_commits(self):
        tx = [(990,1100,1000,"valid",True), (1000,2009,2000,"valid",False),
              (1100,1300,1299,"mvcc",False),(1900,1910,None,"not_in_block",False),
              (1999,2500,2499,"valid",True),(2000,2100,2100,"valid",True)]
        data = analysis.score(tx,[(1000,2000,100)])
        self.assertEqual((data["blockTPS"],data["validTPS"]),(2,1))
        self.assertEqual((data["sent"],data["issuedValid"],data["issuedNotInBlock"]),(4,2,1))
        self.assertEqual((data["valid500"],data["valid1000"]),(1,2))
        self.assertEqual(data["p95Ms"],501)

    def test_exposure_uses_effective_time_and_clips_to_segment(self):
        events = [dict(effective=800,count=20),dict(effective=1400,count=50),dict(effective=2000,count=10)]
        e = analysis.exposure(10,events,1000,2000)
        self.assertEqual((e["cap10Sec"],e["cap20Sec"],e["cap50Sec"]),(0,.4,.6))

    def test_replay_rejects_wrong_target_and_premature_confirmation(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for i in range(10):
                (folder / f"samples-{i}.csv").write_text(
                    "2000,50,45\n4000,100,95\n4500,112,107\n5000,125,120\n5500,137,132\n6000,150,145\n")
            live = feedback.Live(folder, "V1", 0)
            self.assertIsNone(live.poll(4500, False))
            self.assertEqual(live.poll(5000, False), 50)
            self.assertIsNone(live.poll(5500, True))
            live.control.current = 50
            self.assertIsNone(live.poll(6000, False))
            trial = dict(policy="V1", count=10, timeout="4s")
            event = dict(decision=5000, command=5010, effective=5700, returned=5900, count=50, timeout="4s")
            feedback.verify(folder, trial, 0, 6500, [event])
            for bad in (dict(event, count=20), dict(event, returned=6100)):
                with self.assertRaises(ValueError):
                    feedback.verify(folder, trial, 0, 6500, [bad])


class PublishedDynamic(unittest.TestCase):
    """Validate the published tables without a live network or private run directory."""
    root = run.ROOT / "docs/results/dynamic-01"

    @classmethod
    def table(cls, name):
        with (cls.root / (name + ".csv")).open(encoding="utf8", newline="") as f:
            return list(csv.DictReader(f))

    def test_schedule_and_ledger_totals(self):
        env = read(self.root / "environment.json")
        rows = self.table("trials")
        heights = {(h["batch"], h["label"]): h for h in self.table("heights")}
        self.assertEqual((len(rows), len(heights), len(env["batches"])), (32, 32, 4))
        for batch, info in env["batches"].items():
            plan = info["plan"]
            self.assertEqual(plan, dynamic.plan_for(plan[0]["rep"], env["seed"]))
            keys = ("scenario", "policy", "rep", "seed", "mode", "count", "timeout")
            self.assertEqual([tuple(r[k] for k in keys) for r in rows if r["batch"] == batch],
                             [tuple(str(t[k]) for k in keys) for t in plan])
        for r in rows:
            h = heights.pop((r["batch"], r["label"]))
            self.assertEqual(int(h["endHeight"])-int(h["startHeight"]), int(r["blocks"])+int(r["switches"]))
            self.assertEqual(h["stale"], r["mvcc"])
            self.assertEqual(int(r["versionedReads"]), int(r["valid"])+int(r["mvcc"]))
            self.assertEqual(int(r["n"]), int(r["versionedReads"])+int(r["notInBlock"]))
            self.assertEqual(r["notInBlock"], r["endorsementMismatch"])
            self.assertLessEqual(int(r["valid500"]), int(r["valid1000"]))
            self.assertLessEqual(int(r["valid1000"]), int(r["valid2000"]))
            self.assertLessEqual(int(r["valid2000"]), int(r["issuedValid"]))
            self.assertAlmostEqual(float(r["good1000TPS"]), int(r["valid1000"])/float(r["seconds"]), places=5)
        main = [r for r in rows if r["scenario"] != "probe"]
        self.assertEqual(len(main), 30)
        self.assertTrue(all(int(r["sent"]) == 27000 for r in main))
        keys = ("n", "valid", "mvcc", "notInBlock", "other", "unknown", "timeouts", "switches")
        self.assertEqual([sum(int(r[k]) for r in main) for k in keys],
                         [855000, 693375, 158073, 3552, 0, 0, 0, 94])

    def test_group_means_and_paired_differences(self):
        trials = self.table("trials")
        pairs = self.table("pairs")
        groups = self.table("groups")
        self.assertEqual((len(groups), len(pairs)), (12, 25))
        for g in groups:
            rows = [r for r in trials if (r["scenario"], r["policy"]) == (g["scenario"], g["policy"])]
            self.assertEqual(len(rows), int(g["reps"]))
            for k in analysis.STATS:
                self.assertAlmostEqual(sum(float(r[k]) for r in rows)/len(rows),
                                       float(g[k+"Mean"]), delta=.000011)
        for p in pairs:
            arms = {r["policy"]: r for r in trials if all(r[k] == p[k] for k in ("scenario", "rep", "seed"))}
            self.assertEqual(p["target"], "V1")
            for k in analysis.STATS:
                diff = float(arms["V1"][k])-float(arms[p["base"]][k])
                self.assertAlmostEqual(diff, float(p[k+"Delta"]), delta=.000016)

    def test_high_intervals_and_charts(self):
        intervals = self.table("high_intervals")
        high = [p for p in self.table("phases") if p["rate"] == "250"]
        self.assertEqual((len(intervals), len(high)), (366, 32))
        for p in high:
            bins = [b for b in intervals if (b["batch"], b["label"]) == (p["batch"], p["label"])]
            for k in ("sent", "issuedValid", "valid1000"):
                self.assertEqual(sum(int(b[k]) for b in bins), int(p[k]))
            if p["scenario"] == "burst" and p["policy"] == "Feedback":
                self.assertEqual(float(p["cap50Sec"]), 0)
        burst = [b for b in intervals if b["scenario"] == "burst" and b["policy"] == "V1"]
        self.assertEqual([sum(int(b["sent"])-int(b["issuedValid"]) for b in burst if float(b["onsetSec"]) == t)
                          for t in (0, 5, 10)], [6989, 218, 0])
        for name, svg in plot_dynamic.render(self.root).items():
            self.assertEqual(svg, (self.root / name).read_text(encoding="utf8"))
