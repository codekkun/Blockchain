import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "experiments"))

from cpu015_v31 import ARMS, RATES, batches, classify_by_rate
from local_v21 import MS, Recovery
from policy_observer import observation


class QuotaStudy(unittest.TestCase):
    def test_complete_pairs(self):
        groups = list(batches())[1:13]
        points = [t for group in groups for t in group[1:]]
        self.assertEqual(len(points), 96)
        self.assertEqual(sum(s * r for t in points for s, r in t["stages"]), 966000)
        for rep in range(1, 4):
            batch = groups[(rep - 1) * 4 : rep * 4]
            self.assertEqual({g[0]["policy"] for g in batch}, set(ARMS))
            for four in zip(*batch):
                self.assertEqual(len({(t["seed"], str(t["stages"])) for t in four}), 1)
                self.assertTrue(all(t["timeout"] == "4s" and t["mode"] == "W1" for t in four))
            self.assertEqual(
                {t["stages"][0][1] for t in batch[0] if t["scenario"].startswith("T")}, set(RATES)
            )

    def test_long_recovery(self):
        control = Recovery("rate31")
        for n in range(1, 33):
            self.assertEqual(control.step(0, 1, 0, n, 0), (10 if n < 32 else 50, 0))
        self.assertEqual(control.step(1399 * MS, 0, 0, 1, 1399 * MS), (50, 0))
        self.assertEqual(control.step(1400 * MS, 0, 0, 2, 1399 * MS), (10, 0))

    def test_observation_excludes_future_and_nonledger_terminations(self):
        m = observation(
            [1, 2500, 2900, 3000],
            [(2600, 2500, "a"), (2901, 2900, "b")],
            {"a": 2599, "b": 3000, "c": 500},
            3000,
        )
        self.assertEqual(m, {"current_tps": 1, "throughput": 0.5, "latency": 0.1, "pending_tx": 1})
        self.assertIsNone(observation([0], [], {}, 2000)["latency"])

    def test_preceding_rate_not_execution_order(self):
        scores = [
            {
                "target": n,
                "actual": n,
                "ratio": 0.94,
                "delay": n / 100,
                "backlog": False,
                "missing": 0,
                "scenario": "T" + str(n),
            }
            for n in [200, 100, 150]
        ]
        classify_by_rate(scores)
        self.assertEqual(
            [s["label"] for s in scores], ["OVERLOAD_CANDIDATE", "UNCERTAIN", "OVERLOAD_CANDIDATE"]
        )
