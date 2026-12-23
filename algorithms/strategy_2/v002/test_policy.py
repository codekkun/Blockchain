"""基于独立人工窗口测试策略决策，不访问网络或实验结果。"""
from itertools import product
import unittest

from .policy import Policy


class Strategy2Tests(unittest.TestCase):
    def setUp(self):
        self.policy = Policy()
        self.select = self.policy.select_block_size

    def test_light_load_keeps_small_blocks(self):
        self.assertEqual([self.select(20, 19, 0.25, 2, 10) for _ in range(5)], [10] * 5)

    def test_high_input_is_enough_before_backlog_builds(self):
        self.assertEqual(self.select(159.5, 159.5, 0.08, 1, 10), 10)
        self.assertEqual(self.select(160, 160, 0.08, 1, 10), 50)
        # 即使上一次配置建议还未被采纳，仍根据实测输入和当前档位建议。
        self.assertEqual(self.select(300, 298, None, 2, 10), 50)
        self.assertEqual(self.select(500, 170, 2.8, 720, 50), 50)

    def test_invalid_confirmations_count_towards_throughput(self):
        # 2 秒内进块 180 笔，全部无效。90 TPS 恰好仍达到输入的 90%。
        self.assertEqual(self.select(100, 90, 0.6, 22, 30), 30)
        self.assertEqual(self.select(100, 90, 0.6, 90, 10), 10)
        self.assertEqual(self.select(100, 89.5, 0.6, 90, 10), 50)

    def test_emergency_respects_both_backlog_thresholds(self):
        for size, pending, wanted in [(10, 49, 10), (10, 50, 50), (40, 79, 40), (40, 80, 50)]:
            with self.subTest(size=size, pending=pending):
                self.policy.reset()
                self.assertEqual(self.select(100, 60, None, pending, size), wanted)

    def test_pending_grows_in_two_deficit_windows(self):
        self.assertEqual(self.select(100, 75, 0.25, 6, 10), 10)
        self.assertEqual(self.select(100, 82, 0.28, 9, 10), 10)
        self.assertEqual(self.select(100, 80, 0.3, 10, 10), 50)

    def test_high_pending_alone_does_not_force_expansion(self):
        self.assertEqual(self.select(100, 100, 1.0, 100, 10), 10)
        self.assertEqual(self.select(100, 102, 1.2, 150, 10), 10)
        self.assertEqual(self.select(100, 72, 1.1, 25, 10), 10)
        self.assertEqual(self.select(100, 72, 1.1, 25, 10), 10)

    def test_no_confirmation_does_not_force_shrink(self):
        self.assertEqual(self.select(100, 60, None, 130, 40), 50)
        self.assertEqual([self.select(60, 60, None, 3, 50) for _ in range(6)], [50] * 6)

    def test_shrinking_needs_three_low_windows_with_same_readback(self):
        for rate in (120.5, 120, 120, 121, 120, 120):
            self.assertEqual(self.select(rate, rate, 0.4, 3, 50), 50)
        self.assertEqual(self.select(110, 110, 0.3, 5, 40), 40)
        self.assertEqual(self.select(100, 100, 0.2, 4, 40), 40)
        self.assertEqual(self.select(100, 100, 0.2, 3, 40), 10)

    def test_hold_while_draining_and_restart_counts(self):
        low = 100, 100, 0.1, 5, 50
        self.assertEqual([self.select(*low) for _ in range(2)], [50, 50])
        for pending in (125, 50, 17, 6, 0):
            self.assertEqual(self.select(0, 40, 0.6, pending, 50), 50)
        self.assertEqual([self.select(*low) for _ in range(3)], [50, 50, 10])

    def test_pending_one_block_prevents_downshift(self):
        self.assertEqual([self.select(80, 90, 0.5, 50, 50) for _ in range(5)], [50] * 5)

    def test_readback_and_reset_clear_pressure_history(self):
        self.assertEqual(self.select(100, 70, 0.1, 12, 10), 10)
        self.assertEqual(self.select(100, 75, 0.1, 20, 20), 20)
        self.policy.reset()
        self.assertEqual(self.select(100, 61, 0.3, 25, 20), 20)
        self.assertEqual(self.select(100, 55, 0.4, 33, 20), 50)

    def test_reset_clears_low_history_and_instances_are_independent(self):
        low = 90, 90, 0.2, 1, 50
        self.assertEqual([self.select(*low) for _ in range(2)], [50, 50])
        self.assertEqual(Policy().select_block_size(*low), 50)
        self.policy.reset()
        self.assertEqual([self.select(*low) for _ in range(3)], [50, 50, 10])

    def test_deterministic_replay_and_legal_outputs(self):
        sizes = (10, 20, 30, 40, 50)
        events = list(product((10, 80.5, 160, 320), (0, 100, 310), (None, 0.1, 1.2),
                              (0, 20, 105), sizes))
        first = [self.select(*r) for r in events]
        self.assertTrue(all(type(value) is int and value in sizes for value in first))
        self.policy.reset()
        self.assertEqual([self.select(*r) for r in events], first)


if __name__ == "__main__":
    unittest.main()
