import inspect
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch
from algorithms.loader import load_class

from algorithms.interface import SIZES, decide, new_trial, valid_size

MODULE = "fixed"
ROWS = json.loads((Path(__file__).parent / "fixtures" / "windows.json").read_text(encoding="utf8"))
FIELDS = "current_tps throughput latency pending_tx current_size".split()


class Contract(unittest.TestCase):
    def test_versions(self):
        with patch("algorithms.loader.import_module") as load:
            for n in (1, 2, 3):
                for version in ("v001", "v002"):
                    name = f"strategy_{n}.{version}"
                    load_class(name)
                    load.assert_called_with(f"algorithms.{name}.policy")
            load.reset_mock()
            for bad in ("strategy_1", "strategy_4.v001", "strategy_1.v000",
                        "strategy_1.latest", "strategy_2.v1", "../fixed", "fixed.v001"):
                with self.assertRaises(ValueError):
                    load_class(bad)
            load.assert_not_called()

    def test_module(self):
        a, b = new_trial(MODULE), new_trial(MODULE)
        self.assertIsNotNone(a)
        self.assertIsNotNone(b)
        self.assertIsNot(a, b)
        self.assertEqual(list(inspect.signature(a.select_block_size).parameters), FIELDS)
        self.assertFalse(inspect.signature(a.reset).parameters)

        def replay(policy):
            outputs = []
            for row in ROWS[:4] * 2:
                args = [row[k] for k in FIELDS]
                value = policy.select_block_size(*args)
                self.assertTrue(valid_size(value), (row, value))
                outputs.append(value)
            return outputs

        first = replay(a)
        a.reset()
        again, fresh = replay(a), replay(b)
        if MODULE in ("fixed", "template"):
            self.assertEqual(first, again)
            self.assertEqual(first, fresh)

    def test_fixed(self):
        p = new_trial("fixed")
        self.assertIsNotNone(p)
        for size in SIZES:
            for row in ROWS[:4]:
                self.assertEqual(decide(p, *[row[k] for k in FIELDS[:-1]], size), size)

    def test_invalid_only_and_no_confirmation(self):
        p = Mock()
        p.select_block_size.return_value = 50
        for row in ROWS[2:4]:
            args = [row[k] for k in FIELDS]
            self.assertEqual(decide(p, *args), 50)
            p.select_block_size.assert_called_with(*args)
        self.assertEqual(ROWS[2]["throughput"], 180 / 2)
        self.assertIsNone(ROWS[3]["latency"])

    def test_missing(self):
        p = Mock()
        for row in ROWS[4:]:
            with self.assertLogs("algorithms.interface"):
                self.assertEqual(decide(p, *[row[k] for k in FIELDS],
                                        monitoring_ok=row["monitoring_ok"]), row["current_size"])
        for args in [(None, 1, 1, 0), (1, None, 1, 0), (1, 1, float("nan"), 0),
                     (1, 1, None, -1)]:
            with self.assertLogs("algorithms.interface"):
                self.assertEqual(decide(p, *args, 20), 20)
        with self.assertLogs("algorithms.interface"):
            self.assertIsNone(decide(p, 0, 0, None, 0, None))
        p.select_block_size.assert_not_called()

    def test_reset(self):
        class Counter:
            def reset(self):
                self.calls = 0

            def select_block_size(self, *args):
                self.calls += 1
                return self.calls * 10

        p = Counter()
        p.reset()
        args = (0, 0, None, 0, 10)
        self.assertEqual([decide(p, *args) for _ in range(2)], [10, 20])
        p.reset()
        self.assertEqual(decide(p, *args), 10)

    def test_bad_return(self):
        p = Mock()
        for value in [True, 20.0, "10", None, 0, 15, 60]:
            p.select_block_size.return_value = value
            with self.assertLogs("algorithms.interface") as logs:
                self.assertEqual(decide(p, 5, 4, None, 1, 30), 30)
            self.assertIn("invalid_return", logs.output[0])

    def test_error(self):
        p = Mock()
        p.select_block_size.side_effect = RuntimeError("test")
        with self.assertLogs("algorithms.interface", "ERROR") as logs:
            self.assertEqual(decide(p, 1, 1, None, 1, 40), 40)
        self.assertIn("RuntimeError", logs.output[0])
        with self.assertLogs("algorithms.interface"):
            self.assertIsNone(new_trial("../bad"))
            self.assertEqual(decide(None, 1, 1, None, 1, 40), 40)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("python -B -m tests.test_interface fixed")
    MODULE = sys.argv.pop()
    unittest.main(verbosity=2)
