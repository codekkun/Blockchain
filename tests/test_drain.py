"""Stopping-time controls. These small fixtures are not measurements."""
from collections import Counter
import itertools
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "experiments"))
import drain
from run import spec


def fixture(tail, failures=()):
    records = []
    for seq in range(1, 131+tail*10):
        for w in range(10):
            height = (seq-1)//3 + 1
            index = (seq-1)%3*10+w
            sent = (seq-41)*100
            delay = 4000 if seq == 130 and tail == 0 else 120
            if (w, seq) in failures:
                values = [None]*6
            else:
                values = [height, index, 0, 0, sent+delay, 0]
            records.append([w, seq, sent, sent+delay+10, int(values[-1] == 0), 0, 0, *values])
    return records


class TailControls(unittest.TestCase):
    def test_same_prefix_balanced_positions_and_neighbors(self):
        orders, total = [], 0
        for rep in drain.REPS:
            p = drain.plan_for(rep)
            self.assertEqual(len({r["seed"] for r in p}), 1)
            order = [(t["count"], t["timeout"], t["tail"]) for t in p]
            self.assertCountEqual(order, drain.CONDITIONS)
            orders.append(order)
            for t in p:
                self.assertEqual(t["warmup"], 4)
                self.assertEqual(t["stages"], [[13+t["tail"], 100]])
                total += spec(t)["test"]["rounds"][0]["txNumber"]
        self.assertEqual(total, 89600)
        for col in zip(*orders):
            self.assertCountEqual(col, drain.CONDITIONS)
        self.assertEqual(Counter((u, v) for row in orders for u, v in zip(row, row[1:])),
                         Counter(itertools.permutations(drain.CONDITIONS, 2)))

    def test_tail_is_not_scored_but_helps_fill_last_block(self):
        stop = drain.score(fixture(0), 0)
        more = drain.score(fixture(2, [(0, 131), (2, 150)]), 2)
        self.assertEqual((more["valid1000"], stop["valid1000"]), (900, 890))
        self.assertEqual((stop["last10MinBlockSize"], more["last10MinBlockSize"]), (10, 29))
        self.assertEqual((stop["last10MedianMs"], more["last10MedianMs"]), (4000, 120))
        self.assertEqual((stop["first890OK"], more["first890OK"]), (890, 890))
        self.assertEqual(more["notInBlock"], 0)

    def test_group_by_sequence_even_if_issued_late(self):
        records = fixture(2, [(1, 41)])
        row = next(r for r in records if r[0:2] == [0, 130])
        row[2], row[-2] = 9000, 10000
        result = drain.score(records, 2)
        self.assertEqual((result["outsideWindow"], result["last10OK"], result["notInBlock"]), (1, 10, 1))
        with self.assertRaisesRegex(ValueError, "quota"):
            drain.score(records[:-1], 2)
        with self.assertRaisesRegex(ValueError, "sequence"):
            drain.score(records[1:] + [records[1]], 2)

    def test_pair_requires_seed_and_two_distinct_conditions(self):
        a = dict(rep=1, count=30, timeout="4s", seed=3, tail=0, **drain.score(fixture(0), 0))
        b = dict(rep=1, count=30, timeout="4s", seed=3, tail=2, **drain.score(fixture(2), 2))
        row = drain.pair([a, b])[0]
        self.assertEqual((row["delta"], row["first890Delta"], row["last10Delta"]), (10, 0, 10))
        with self.assertRaisesRegex(ValueError, "seed"):
            drain.pair([a, dict(b, seed=4)])
        with self.assertRaisesRegex(ValueError, "Duplicated"):
            drain.pair([a, b, a])


if __name__ == "__main__":
    unittest.main()
