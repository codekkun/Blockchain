import unittest

from .policy import Policy


class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.p = Policy()
        self.call = self.p.select_block_size

    def test_direct_jump_and_unapplied_advice(self):
        for _ in range(3):
            self.assertEqual(self.call(150, 150, 0.1, 10, 10), 50)
        self.assertEqual(self.call(100, 100, 0.1, 10, 10), 10)

    def test_reset_clears_pressure(self):
        self.call(100, 100, 0.1, 19, 10)
        self.assertEqual(self.call(100, 90, 0.1, 20, 10), 50)
        self.p.reset()
        self.assertEqual(self.call(100, 90, 0.1, 20, 10), 10)

    def test_no_confirmation_or_long_latency(self):
        for v in (None, 0.5, 1.2):
            self.assertEqual(self.call(100, 55, v, 21, 10), 50)
        for _ in range(10):
            self.assertEqual(self.call(50, 50, None, 2, 50), 50)

    def test_drain_lock(self):
        for queued, out in [(51, 0), (1, 250), (0, 150), (0, 0)]:
            for _ in range(8):
                self.assertEqual(self.call(0, out, None, queued, 50), 50)

    def test_cooldown_invalid_only_and_reset(self):
        # Completed confirmations include invalid transactions.
        for _ in range(2):
            self.p.reset()
            self.assertEqual([self.call(90, 90, 0.6, 12, 50) for _ in range(6)], [50] * 5 + [10])
            self.assertEqual(self.call(90, 90, 0.6, 12, 10), 10)

    def test_boundaries(self):
        self.assertEqual(self.call(142, 142, 0.1, 5, 10), 10)
        self.assertEqual(self.call(143, 143, 0.1, 5, 10), 50)
        self.assertEqual(self.call(100, 92, 0.1, 21, 10), 10)
        self.assertEqual(self.call(100, 91, 0.1, 22, 10), 50)
        for _ in range(7):
            self.assertEqual(self.call(115, 115, 0.2, 50, 50), 50)
        self.assertEqual([self.call(115, 115, 0.2, 49, 50) for _ in range(4)], [50, 50, 50, 10])
