import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "experiments"))

import cpu015 as sweep
from local_v21 import MS, Recovery


class SweepTests(unittest.TestCase):
    def test_matrix_and_scoped_overlay(self):
        groups = list(sweep.batches())
        self.assertEqual([g[0]["policy"] for g in groups], list(sweep.ARMS))
        self.assertEqual(sum(t["stages"][0][0] * t["stages"][0][1] for g in groups for t in g), 127500)
        for triple in zip(*groups):
            self.assertEqual([t["count"] for t in triple], [10, 50, 50])
            self.assertEqual(len({str(sweep.run.spec(t)) for t in triple}), 1)
        old = sweep.lab.COMPOSE[:], sweep.lab.TOOLS[:]
        with sweep.deployment(groups[0][0]):
            self.assertTrue(sweep.lab.COMPOSE[-1].endswith("compose.cpu015.yaml"))
            self.assertEqual(sweep.lab.TOOLS[: len(sweep.lab.COMPOSE)], sweep.lab.COMPOSE)
        self.assertEqual(old, (sweep.lab.COMPOSE, sweep.lab.TOOLS))

    def test_v3_gate_and_recovery(self):
        c = Recovery("rate3")
        for n in range(1, 33):
            expected = (10, 15) if n < 12 else (10, 0) if n < 32 else (50, 0)
            self.assertEqual(c.step(n * MS, 1, 0, n, MS), expected)
        self.assertEqual(c.step(600 * MS, 0, 500 * MS, 1, 600 * MS), (50, 0))
        self.assertEqual([e[1] for e in c.events], ["restart"])
        self.assertEqual(c.step(1100 * MS, 0, 0, 2, 600 * MS), (10, 15))

    def test_whole_includes_drain_conflicts_and_excludes_timeouts_from_latency(self):
        cpu = [
            {
                "time": i,
                "usage_usec": i * 150,
                "nr_periods": i // 100,
                "nr_throttled": i // 200,
                "throttled_usec": i * 300,
            }
            for i in range(0, 16001, 2000)
        ]
        tx = [
            {
                "sent": i * 20,
                "final": i * 20 + 100,
                "commit": i * 20 + 80,
                "confirmed": 1,
                "timeout": 0,
                "code": 11,
                "height": i // 10,
            }
            for i in range(500)
        ]
        tx[0]["code"] = 0
        tx[-1].update(final=12000, commit=12500, confirmed=0, timeout=1)
        s, w = sweep.metrics(next(sweep.batches())[0], tx, cpu, None)
        self.assertEqual((s["total"], s["valid"], s["actual"]), (40, 0.08, 50))
        self.assertEqual((s["all_delay"], s["all_confirmed"], s["drain_s"]), (0.1, 499, 2.5))
        self.assertEqual((s["cores"], w[0]["pending"]), (0.15, 5))
        tx[-1].update(commit=-1, code=-1, height=-1)
        self.assertEqual(sweep.metrics(next(sweep.batches())[0], tx, cpu, None)[0]["committed"], 499)

    def test_candidate_bounds(self):
        for actual, ratio, growth, backlog, missing, label in [
            (95, 0.95, None, False, 0, "TRACKING"),
            (94, 0.94, 0.2, True, 0, "INVALID"),
            (100, 0.94, 0.2, False, 0, "OVERLOAD_CANDIDATE"),
            (100, 0.94, None, True, 0, "OVERLOAD_CANDIDATE"),
            (100, 0.94, None, False, 0, "UNCERTAIN"),
            (100, 0.95, 0.25, True, 0, "UNCERTAIN"),
            (100, 0.94, 0.3, True, 1, "INVALID"),
        ]:
            self.assertEqual(sweep.classify(actual, 100, ratio, growth, backlog, missing), label)
