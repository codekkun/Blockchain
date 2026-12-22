"""独立离线测试。只向策略提供 v1 的五项观测。"""
import unittest
from itertools import product

from algorithms.strategy_2 import Policy


class Strategy2Tests(unittest.TestCase):
    def setUp(self):
        self.policy = Policy()
        self.select = self.policy.select_block_size

    def test_light_load_and_idle(self):
        self.assertEqual(self.select(20, 19, 0.25, 2, 10), 10)
        self.assertEqual([self.select(0, 0, None, 0, 50) for _ in range(3)], [50, 50, 10])

    def test_all_upward_boundaries(self):
        for rate, size in [(0, 10), (50, 10), (50.5, 20), (100, 20), (100.5, 30),
                           (150, 30), (150.5, 40), (200, 40), (200.5, 50), (500, 50)]:
            with self.subTest(rate=rate):
                self.assertEqual(self.select(rate, rate, 0.2, 1, 10), size)

    def test_overload_needs_both_signals(self):
        self.assertEqual(self.select(500, 170, 2.8, 720, 50), 50)
        self.assertEqual(self.select(120, 90, 0.2, 59, 20), 30)
        self.assertEqual(self.select(120, 90, 0.2, 60, 20), 50)
        self.assertEqual(self.select(100, 60, 0.2, 79, 40), 40)
        self.assertEqual(self.select(100, 60, 0.2, 80, 40), 50)
        self.assertEqual(self.select(100, 105, 0.2, 80, 40), 40)

    def test_invalid_confirmations_are_counted(self):
        # 180 笔全无效的确认在 2 秒窗也有 90 TPS。恰好 90% 不触发应急扩容。
        self.assertEqual(self.select(100, 90, 0.6, 22, 30), 30)
        self.assertEqual(self.select(100, 90, 0.6, 60, 10), 20)
        self.assertEqual(self.select(100, 89.5, 0.6, 60, 10), 50)

    def test_no_confirmation(self):
        self.assertEqual(self.select(100, 60, None, 130, 40), 50)
        self.assertEqual([self.select(20, 20, None, 1, 50) for _ in range(5)], [50] * 5)

    def test_hysteresis_and_slow_confirmation_boundary(self):
        self.assertEqual([self.select(40.5, 40.5, 0.6, 2, 20) for _ in range(4)], [20] * 4)
        self.assertEqual([self.select(40, 40, 0.499, 2, 20) for _ in range(3)], [20, 20, 10])
        self.policy.reset()
        self.assertEqual([self.select(40, 40, 0.5, 2, 20) for _ in range(2)], [20, 10])

    def test_low_sample_does_not_cancel_a_second_peak(self):
        self.assertEqual(self.select(20, 20, 0.3, 2, 50), 50)
        self.assertEqual(self.select(250, 240, 0.3, 8, 50), 50)
        self.assertEqual([self.select(20, 20, 0.3, 2, 50) for _ in range(3)], [50, 50, 10])

    def test_reset_and_instance_isolation(self):
        args = 20, 20, 0.1, 2, 50
        self.assertEqual([self.select(*args) for _ in range(2)], [50, 50])
        self.assertEqual(Policy().select_block_size(*args), 50)
        self.policy.reset()
        self.assertEqual([self.select(*args) for _ in range(3)], [50, 50, 10])

    def test_readback_and_candidate_changes_restart_streak(self):
        for rate, size in [(20, 50), (20, 50), (20, 40), (70, 40), (70, 40)]:
            self.assertEqual(self.select(rate, rate, 0.15, 4, size), size)
        self.assertEqual(self.select(70, 70, 0.15, 4, 40), 20)
        # 建议还未生效时可以重发，生效后从回读档位重新决定。
        self.assertEqual(self.select(70, 70, 0.15, 4, 40), 20)
        self.assertEqual(self.select(70, 70, 0.15, 4, 20), 20)

    def test_recovery_without_input_drop(self):
        self.assertEqual(self.select(100, 60, 0.7, 110, 20), 50)
        self.assertEqual([self.select(100, 100, 0.2, 8, 50) for _ in range(3)], [50, 50, 30])

    def test_backlog_after_peak_does_not_lock_largest_size(self):
        self.assertEqual(self.select(250, 140, 1.0, 300, 10), 50)
        self.assertEqual(self.select(20, 0, None, 120, 50), 50)
        self.assertEqual(self.select(20, 25, 0.6, 50, 50), 50)
        self.assertEqual([self.select(20, 20, 0.6, 3, 50) for _ in range(2)], [50, 10])

    def test_output_domain_and_deterministic_replay(self):
        sizes = (10, 20, 30, 40, 50)
        cases = list(product((0, 20, 95.5, 260), (0, 100, 300), (None, 0, 0.7),
                             (0, 5, 100), sizes))
        first = [self.select(*args) for args in cases]
        self.assertTrue(all(type(x) is int and x in sizes for x in first))
        self.policy.reset()
        self.assertEqual([self.select(*args) for args in cases], first)


if __name__ == "__main__":
    unittest.main()
