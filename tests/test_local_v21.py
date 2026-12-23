import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "experiments"))

from local_v2 import trial as old_trial
from local_v21 import ARMS, MS, Recovery, batches, trial, validate_cuts
from run import spec


class RecoveryTests(unittest.TestCase):
    def test_matrix(self):
        plan = list(batches())
        self.assertEqual(len(plan), 24)
        flat = [t for b in plan for t in b]
        self.assertEqual(len(flat), 87)
        self.assertEqual(sum(spec(t)["test"]["rounds"][0]["txNumber"] for t in flat), 1001580)
        for t in flat[:7]:
            self.assertTrue(t["diagnostic"])
            self.assertEqual(t["seed"], old_trial(5, t["scenario"], "Rate-V2")["seed"])
        for rep in range(1, 6):
            for scene in ("sync", "stagger", "fall", "burst"):
                group = [t for t in flat[7:] if t["rep"] == rep and t["scenario"] == scene]
                self.assertEqual({t["policy"] for t in group}, set(ARMS))
                self.assertEqual(len({t["seed"] for t in group}), 1)
                self.assertNotEqual(group[0]["seed"], old_trial(rep, scene, "Rate-V2")["seed"])

    def test_pause_then_flush(self):
        for mode in ("rate30", "rate50"):
            c = Recovery(mode)
            for k in range(32):
                c.step(k, 0, 0, k % 10 + 1, 0)
            for j in range(10):
                decision = c.step(500 * MS + 20000 * j, 0, 500 * MS if j == 0 else 0, j + 1, 500 * MS)
                self.assertEqual(decision, (30 if mode == "rate30" else 50, 0))
            self.assertEqual(c.events[0][1], "restart")

    def test_wave_is_not_enough(self):
        c = Recovery("rate30")
        for w in range(8):
            for j in range(10):
                self.assertEqual(c.step(w * 100 * MS + j * 20000, 0, 0, j + 1, w * 100 * MS), (10, 15))
            c.emit(w * 100 * MS + 200000)
        for j in range(10):
            target, _ = c.step(701 * MS + j * 20000, 0, 0, j + 1, 701 * MS)
        self.assertEqual(target, 30)

    def test_latched_target_and_timer(self):
        t = trial(1, "stagger", "Rate-V2-30")
        a = list(range(10))
        b = list(range(10, 30))
        head = {
            "height": 3,
            "at": 9,
            "reason": "local10",
            "high": False,
            "arrivals": a,
            "inflight": [0] * 10,
            "targets": [10] * 10,
            "delays": [15] * 10,
            "stalls": [0] * 10,
        }
        tail = {
            "height": 4,
            "at": 120 * MS + 10,
            "reason": "pressure",
            "high": True,
            "arrivals": b,
            "inflight": [0] * 10 + [2] + [0] * 9,
            "targets": [10] * 9 + [30] + [50] * 10,
            "delays": [15] * 9 + [0] * 11,
            "stalls": [0] * 20,
        }
        self.assertTrue(validate_cuts([head, tail], {3: 10, 4: 20}, t))
        for bad in (dict(tail, at=120 * MS), dict(tail, targets=tail["targets"][:-1] + [30])):
            with self.assertRaises(ValueError):
                validate_cuts([head, bad], {3: 10, 4: 20}, t)
