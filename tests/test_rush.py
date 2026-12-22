import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "experiments"))
import feedback
import rush
import rush_results as results


class RushTest(unittest.TestCase):
    def test_cutoffs_are_inclusive_and_invalid_last_writes_never_count(self):
        rows = [(w, j, 27950, 28100, 1, 0, 0, 1, 0, 0, 0, 29000, 0)
                for w in range(10) for j in range(423,433)]
        rows[0] = (*rows[0][:-2], 28999, 11)
        rows[1] = (*rows[1][:-2], 29001, 0)
        updates = results.final_updates(rows)
        self.assertEqual(results.ready_by(updates, 1000), 98)
        self.assertEqual(results.ready_by(updates, 1001), 99)
        self.assertIsNone(updates[3]["validFromEnd"])
        with self.assertRaises(ValueError):
            results.final_updates(rows[1:] + rows[1:2])

    def test_all_budgets_distinguish_exclusion_ties_and_wins(self):
        rows = [dict(policy=p, rep=i, lowP95=(100 if p in results.ONLINE else 200)+i,
                     ok=100 if p in results.ONLINE else 80, highOK=60)
                for p in rush.POLICIES for i in rush.REPS]
        intervals = results.threshold_ranges(rows)
        self.assertEqual([(r["fromMs"], r["difference"]) for r in intervals],
                         [(0,None),(102,None),(202,60)])
        self.assertEqual(intervals[1]["fixed"], "")
        for row in rows:
            row.update(ok=100, lowP95=None if row["rep"] == 3 else row["lowP95"])
        self.assertEqual(results.threshold_ranges(rows)[-1]["difference"], 0)
        self.assertTrue(all(r["selected"] for r in results.ranking(rows, 202)))
        with self.assertRaises(ValueError):
            results.ranking(rows[:-1], None)

    def test_score_uses_plan_sequence_for_membership_and_actual_times_for_delay(self):
        rows = [(w, j, 0 if j <= 32 else 12000, 200 if j<=32 else 12300,
                 1, 0, 0, 1, 0, 0, 0, 1000 if j<=32 else 13000, 0)
                for w in range(10) for j in range(1,483)]
        rows[8] = (*rows[8][:-2], 1001, 0)
        rows[32] = (*rows[32][:-2], 12990, 11)
        rows[34] = (*rows[34][:-2], None, None)
        rows[35] = (*rows[35][:-2], 13001, 0)
        rows[432] = (*rows[432][:-2], 12999, 11)
        s = results.score(rows, [{"effectiveMs":13520}])
        self.assertEqual((s["ok"], s["lowP95"], s["highOK"], s["firstSwitchMs"]),
                         (4236, 200, 3997, 1520))
        self.assertEqual((s["highConflicts"], s["highMissing"], s["highLate"]), (1, 1, 1))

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

    def test_independent_short_timeout_study(self):
        orders = [rush.plan_for(i, rush.CHALLENGE) for i in rush.REPS]
        for j in range(3):
            self.assertEqual({row[j]["policy"] for row in orders}, set(rush.SHORT))
            self.assertEqual({row[j]["timeout"] for row in orders}, {"20ms", "50ms", "100ms"})
        self.assertEqual({row[0]["study"] for row in orders}, {rush.CHALLENGE})
        self.assertNotIn("Fixed-50-50ms", rush.POLICIES)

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
