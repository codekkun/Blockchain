import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "experiments"))
from local_rate import replay_cuts, schedule
from run import spec


class LocalRateTests(unittest.TestCase):
    def test_matched_stages(self):
        plan = schedule()
        self.assertEqual(len(plan), 20)
        self.assertEqual(sum(spec(t)["test"]["rounds"][0]["txNumber"] for t in plan), 179840)
        self.assertEqual([t["policy"] for t in plan[4:10]], [t["policy"] for t in plan[10:16]][::-1])
        for start, end in ((0,4), (4,10), (10,16), (16,20)):
            for key in ("seed", "stages", "stagger"):
                self.assertTrue(all(t[key] == plan[start][key] for t in plan[start:end]))

    def test_replay_transitions_and_reject_wrong_cut(self):
        sizes = {8: 10, 9: 10, 10: 50, 11: 1}
        cuts = [dict(height=h, high=h==10, reason={10:"max",11:"idle"}.get(h,"local10"),
                     arrivals=[(h-8)*40_000_000 if h<11 else 500_000_000]*n)
                for h,n in sizes.items()]
        changes = replay_cuts(cuts, sizes, "rate")
        self.assertEqual([(c["high"], c["samples"]) for c in changes], [(True,24), (False,1)])
        cuts[2]["reason"] = "idle"
        with self.assertRaises(ValueError):
            replay_cuts(cuts, sizes, "rate")
        with self.assertRaises(ValueError):
            replay_cuts(cuts[:2], sizes, "rate")


class PublishedLocalRate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from local_results import verify
        cls.data = verify()

    def test_calibration_and_complete_cohorts(self):
        scores = self.data["scores"]
        self.assertEqual(len(scores),20)
        for r in scores:
            n = dict(align=1500, sync=4240, stagger=4240, burst=27000)[r["scenario"]]
            self.assertEqual(r["lowN"]+(r["highN"] or 0),n)
            self.assertEqual(n-r["ok"], r["lowN"]-r["lowOK"]+
                             sum(r[k] or 0 for k in ("highMVCC","highMissing","highLate")))
            if r["scenario"]=="align":
                self.assertEqual(r["ok"],1500)

    def test_threshold_replay_matches_transitions(self):
        for row in self.data["sensitivity"]:
            if (row["windowMs"],row["upTPS"],row["downTPS"]) != (200,120,80):
                continue
            end = 180000 if row["scenario"]=="burst" else 28000
            count = sum(e["trial"]==row["trial"] and 0<=e["atMs"]<end for e in self.data["transitions"])
            self.assertEqual(row["lowChanges"]+row["highChanges"], count)

    def test_deadlines_and_cut_order(self):
        for r in self.data["peaks"]:
            if r["policy"] == "Local-Rate":
                self.assertLess(r["detectMs"],200)
                self.assertLess(r["cut50Ms"],500)
                self.assertLess(r["cut50Ms"], r["commit50Ms"])
                self.assertEqual(r["sent"],r["ok"])
        self.assertEqual(len(self.data["peaks"]),28)
        self.assertEqual(len(self.data["cuts"]),3073)

    def test_charts(self):
        from plot_local_rate import render, PUBLISHED
        for name, svg in render(PUBLISHED).items():
            self.assertEqual((PUBLISHED/name).read_text(encoding="utf8"), svg)
