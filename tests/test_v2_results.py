import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "experiments"))

from local_v2 import trial
from v2_results import controller_stats, cpu_stats, pressure_rows, spans


class ResultsTests(unittest.TestCase):
    def test_fall_cohort(self):
        t = trial(1, "fall", "Rate-V2")
        high, low = spans(t)
        self.assertEqual(high, (0, 15000, 126, 500, 250))
        self.assertEqual(low, (15000, 30000, 501, 650, 100))
        self.assertEqual(sum(s * r for s, r in t["stages"]) - 10 * low[3], 200)

    def test_high_fraction_and_backpressure(self):
        cut = {
            "arrivals": [20_000_000, 21_000_000],
            "at": 25_000_000,
            "inflight": [1, 2],
            "targets": [20, 50],
            "delays": [0, 0],
            "reason": "fill",
        }
        r = controller_stats([(0, 20), (30, 50)], [(-1, True), (10, False), (40, True)], [cut], 20)
        self.assertEqual(r["highTimePct"], 50)
        self.assertEqual(r["changes"], 2)
        self.assertEqual(r["highInflight2"], 1)
        self.assertEqual(r["cutMean"], 2)

    def test_pressure_does_not_imply_full_block(self):
        cut = {
            "height": 16,
            "arrivals": list(range(25)),
            "inflight": [2, 2] + [0] * 23,
            "targets": [50, 50] + [25] * 23,
            "at": 25,
            "reason": "fill",
        }
        (row,) = pressure_rows({}, [cut], 0)
        self.assertEqual((row["hits"], row["lastTarget"], row["size"]), (2, 25, 25))

    def test_cpu_skips_other_intervals(self):
        cpu = [[0, 0, 0, 0], [1000, 1, 1, 1], [2000, 5, 5, 5], [3000, 6, 6, 6]]
        r = cpu_stats(cpu, [(0, 2000), (2000, 4000)])
        self.assertEqual(r["ordererCores"], 1)
        self.assertEqual(r["cpuSecondsObserved"], 2)


if __name__ == "__main__":
    unittest.main()
