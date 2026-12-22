import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "experiments"))
import feedback
import rush


class RushTest(unittest.TestCase):
    def test_paired_plan(self):
        orders = []
        for rep in rush.REPS:
            batch = rush.plan_for(rep)
            orders.append([t["policy"] for t in batch])
            self.assertEqual(set(orders[-1]), set(rush.POLICIES))
            self.assertEqual(len(set(t["seed"] for t in batch)), 1)
            self.assertTrue(all(sum(s*r for s,r in t["stages"]) == 4820 for t in batch))
            self.assertEqual({t["policy"]:t["timeout"] for t in batch if t["policy"] in ("Dual","V1")},
                             {"Dual":"100ms", "V1":"4s"})
        self.assertEqual(orders[1], orders[0][::-1])
        self.assertEqual(orders[2], orders[0][4:]+orders[0][:4])

    def test_dual_confirmations_and_hold(self):
        c = feedback.Controller("Dual", 0)
        self.assertFalse(c.observe(4500, 250, 0, False)["change"])
        self.assertTrue(c.observe(5000, 125, 0, False)["change"])
        c.current = 50
        self.assertEqual(c.observe(9500, 80, 0, False)["target"], 50)
        self.assertFalse(c.observe(10000, 20, 0, False)["change"])
        self.assertTrue(c.observe(10500, 20, 0, False)["change"])
        self.assertEqual(feedback.online_timeout("Dual", 50), "200ms")
        self.assertEqual(feedback.online_timeout("Dual", 10), "100ms")
        self.assertEqual(feedback.online_timeout("V1", 50), "4s")
