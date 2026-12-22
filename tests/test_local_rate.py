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
