"""Recheck the reserve-01 decision rule, public evidence and issue-time cohorts."""
import csv
import gzip
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "experiments"))
import compare_study as analysis
import clock_check
import evidence
import feedback
import plot_study
import replay_study
import study


class PairedAnalysis(unittest.TestCase):
    def test_boundary_and_latency_thresholds(self):
        rows = [dict(scenario=s, rep=i, policy=p, valid500="4000", valid1000="5000",
                     valid2000="6000", lowP95Ms=str(310+i) if i < 6 else "")
                for s in study.TRACES for i in study.REPS for p in study.POLICIES]
        boundaries = analysis.budget_sensitivity(rows)
        self.assertEqual({r["fromBudgetMs"] for r in boundaries}, {0, 315})
        self.assertEqual(len(boundaries), len(study.TRACES)*3*2)
        for row in boundaries:
            self.assertEqual(row["eligible"], row["selected"])
            self.assertEqual(len(row["selected"].split()), 6 if row["fromBudgetMs"] == 315 else 0)
        with TemporaryDirectory() as tmp:
            path = Path(tmp)
            with (path / "seconds.csv").open("w", newline="") as f:
                w = csv.writer(f)
                w.writerow(("scenario", "rep", "policy", "sent", "ok1000", "valid"))
                for i in range(90):
                    w.writerow(("waves", 1, "Fixed-30", 100, 100 if i < 89 else 90, 100))
            result, = analysis.stop_sensitivity(path, [dict(scenario="waves", rep=1,
                policy="Fixed-30", valid1000="8990", good1000TPS="99.88889")])
            self.assertEqual((result["first89TPS"], result["lastSecLate"], result["all90OK"]),
                             (100, 10, 8990))

    def test_exact_flip_keeps_zeroes_and_ties(self):
        self.assertEqual(analysis.sign_flip([0] * 6), 1)
        self.assertEqual(analysis.sign_flip([10] * 6), 2/64)
        self.assertEqual(analysis.sign_flip([-3, -2, -1, 0]), 2/8)
        self.assertEqual(analysis.sign_flip([-2, 1, 1]), 1)
        with self.assertRaises(ValueError):
            analysis.sign_flip([])
        r = analysis.paired_differences([(90, 87), (22, 22), (15, 30)], 5)
        self.assertEqual((r["medianDeltaTPS"], r["meanDeltaTPS"]), (0, -.8))
        self.assertEqual((r["wins"], r["draws"], r["losses"]), (1, 1, 1))

    def test_inclusive_budget_and_tied_winners(self):
        trials = [dict(policy=p, rep=i, valid500=1000, valid1000=2000, lowP95Ms=400 if i <= 5 else None)
                  for p in study.POLICIES for i in study.REPS]
        self.assertTrue(all(r["selected"] and r["passes"] == 5 for r in analysis.recommend(trials)))
        self.assertFalse(any(r["selected"] for r in analysis.recommend(trials, budget=399)))
        trials[0].update(valid1000=3000, lowP95Ms=401)
        choices = analysis.recommend(trials)
        self.assertEqual((choices[0]["passes"], choices[0]["selected"]), (4, False))
        self.assertTrue(choices[1]["selected"])
        with self.assertRaises(ValueError):
            analysis.recommend(trials[:-1])
        with self.assertRaises(ValueError):
            analysis.recommend(trials, deadline=1500)

    def test_decisions_are_recomputed_from_observations(self):
        ticks = []
        c = feedback.Controller("V1", -10000)
        for t in range(-7500, 90000, 500):
            r = c.observe(t, 200, 90, False)
            ticks.append(dict(tickMs=t, busy=0, rate=r["rate"], queued=r["queued"],
                              change=int(r["change"]), current=r["current"], target=r["target"]))
            if r["change"]:
                c.current = r["target"]
        events = [dict(decisionMs=-5000, count=50, returnedMs=-4550)]
        analysis.replay_control("V1", ticks, events)
        with self.assertRaisesRegex(ValueError, "Policy"):
            analysis.replay_control("V1", [dict(ticks[0], target=30)] + ticks[1:], events)
        with self.assertRaisesRegex(ValueError, "tail"):
            analysis.replay_control("V1", ticks[:-4], events)
        with self.assertRaisesRegex(ValueError, "Lost switch"):
            analysis.replay_control("V1", ticks, [])
        with self.assertRaisesRegex(ValueError, "Fixed"):
            analysis.replay_control("Fixed-50", ticks, events)


class PublicRecords(unittest.TestCase):
    def test_wall_time_jump_kept_separate_from_elapsed_time(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out / "peer.log").write_text(
                "2026-12-21 12:00:04.300 UTC [mychannel] Committed block [10]\n"
                "2026-12-21 12:00:02.800 UTC [mychannel] Committed block [11]\n"
                "2026-12-21 12:00:03.000 UTC [mychannel] Committed block [12]\n")
            stamps = out / "observed.jsonl"
            stamps.write_text("[10,100]\n[11,205]\n[12,255]\n")
            self.assertEqual(clock_check.compare(out,10,13), dict(intervals=2, utcReversals=1,
                minUtcStepMs=-1500, block=11, sameReceiptStepMs=105, minReceiptStepMs=50))
            stamps.write_text("[10,100]\n[11,90]\n[12,255]\n")
            with self.assertRaisesRegex(ValueError, "Non-monotone"):
                clock_check.compare(out,10,13)

    def test_all_declared_batches_must_have_matching_ledger_boundaries(self):
        t = dict(batch="r1", label="01-W3-30-100", count="30", timeout="4s")
        batches = {"r1": {}}
        self.assertEqual(replay_study.index_heights([t], [t], batches)[("r1", t["label"])], t)
        for trials, heights, manifest in [
            ([], [], batches), ([t], [t], {**batches, "r2": {}}),
            ([t], [t, t], batches), ([t], [dict(t, timeout="200ms")], batches),
            ([t], [dict(t, count="50")], batches), ([t], [dict(t, label="02")], batches),
        ]:
            with self.assertRaises(ValueError):
                replay_study.index_heights(trials, heights, manifest)

    def test_reproduce_historical_question(self):
        path = Path(__file__).resolve().parents[1] / "docs/results/dynamic-01"
        self.assertEqual(plot_study.history(path), (9557, 8669))

    def test_replay_checks_capacity_after_configuration_blocks(self):
        trial = dict(count=10, switches=1, blocks=2)
        heights = dict(startHeight=7, endHeight=10)
        events = [dict(block=8, count=50, effectiveMs=120)]
        sizes, times = {7:10, 9:48}, {7:95, 9:150}
        replay_study.check_blocks(trial, heights, events, sizes, times)
        for number, pattern in ((51, "capacity"), (0, "capacity")):
            with self.assertRaisesRegex(ValueError, pattern):
                replay_study.check_blocks(trial, heights, events, {**sizes, 9:number}, times)
        with self.assertRaisesRegex(ValueError, "monotone"):
            replay_study.check_blocks(trial, heights, events, sizes, {7:95, 9:110})
        with self.assertRaisesRegex(ValueError, "range"):
            replay_study.check_blocks(trial, heights, events, {7:10, 8:20}, times)

    def test_deadlines_by_send_time(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp)
            with (out / "joined.csv").open("w", newline="") as f:
                w = csv.writer(f)
                w.writerow(("sent", "commit", "txid", "result"))
                w.writerows([(99, 150, "warm", "valid"), (100, 600, "a", "valid"),
                             (1099, 2099, "b", "valid"), (1100, 1110, "c", "mvcc"),
                             (1101, None, "d", "not_in_block"), (2099, 4099, "e", "valid"),
                             (2100, 2101, "late", "valid")])
            bins, clients = evidence.seconds(out, 100, 2)
            self.assertEqual(bins[0], dict(second=0, sent=2, valid=2, mvcc=0, missing=0,
                                           ok500=1, ok1000=2, ok2000=2))
            self.assertEqual(bins[1], dict(second=1, sent=3, valid=1, mvcc=1, missing=1,
                                           ok500=0, ok1000=0, ok2000=1))
            self.assertEqual(clients["e"], (1999, 3999))

    def test_invalid_write_does_not_advance_example(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp)
            rows = [dict(org="org3", txid=str(h), height=h, index=0, readBlock=r, readIndex=0, code=c)
                    for h, r, c in [(1, 0, 0), (2, 1, 0), (3, 1, 11), (4, 2, 0)]]
            (out / "blocks.jsonl").write_text("\n".join(map(json.dumps, rows)))
            case = evidence.case_for(out, {str(i): (i, i+5) for i in range(1, 5)}, 1)
            self.assertEqual(case["transactions"][2]["after"], (2, 0))
            self.assertEqual(case["transactions"][3]["after"], (4, 0))

    def test_reject_truncated_stream_or_duplicate_quotas(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "records.csv.gz"
            with gzip.open(path, "wt", encoding="ascii") as f:
                f.write(",".join(replay_study.COLUMNS) + "\n")
            with self.assertRaisesRegex(ValueError, "Missing transaction"):
                list(replay_study.rows_from(path, 1))
            record = (0, 1, 999, 1020, 0, 0, 1, None, None, None, None, None, None)
            with self.assertRaisesRegex(ValueError, "Worker"):
                replay_study.replay({}, [record, record], {}, {}, [], {})


if __name__ == "__main__":
    unittest.main()
