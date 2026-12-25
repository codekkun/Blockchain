import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from algorithms.interface import SIZES, decide

from . import policy as policy_module
from .policy import Policy


HISTORY = [
    (100, 40, 2.0, 20, 10),
    (100, 40, 2.0, 30, 10),
    (100, 40, 2.0, 40, 10),
    (100, 40, 2.0, 50, 10),
    (100, 40, None, 60, 10),
    (100, 40, 2.0, 70, 50),
    (20, 20, 0.2, 2, 50),
    (20, 20, 0.2, 2, 50),
    (20, 20, 0.2, 2, 50),
    (20, 20, 0.2, 2, 50),
    (20, 20, 0.2, 2, 50),
    (20, 20, 0.2, 2, 50),
    (20, 20, 0.2, 2, 40),
    (20, 20, 0.2, 2, 40),
    (20, 20, 0.2, 2, 40),
    (20, 20, 0.2, 2, 40),
    (20, 20, 0.2, 2, 40),
    (20, 20, 0.2, 2, 40),
    (20, 20, 0.2, 2, 40),
    (20, 20, 0.2, 2, 30),
    (20, 20, 0.2, 2, 30),
    (20, 20, None, 2, 30),
    (20, 20, 0.2, 2, 30),
    (20, 20, 0.2, 2, 30),
    (20, 20, 0.2, 2, 30),
    (20, 20, 0.2, 2, 30),
    (20, 20, 0.2, 2, 30),
]


class PolicyBehavior(unittest.TestCase):
    def call(self, policy, current_tps, throughput, latency, pending_tx, current_size):
        value = policy.select_block_size(
            current_tps, throughput, latency, pending_tx, current_size)
        self.assertIs(type(value), int)
        self.assertIn(value, SIZES)
        return value

    def replay(self, policy, rows=HISTORY):
        return [
            self.call(policy, current_tps, throughput, latency, pending_tx, current_size)
            for current_tps, throughput, latency, pending_tx, current_size in rows
        ]

    # 低负载与空闲

    def test_low_load_shrinks_one_step_after_five_observations(self):
        policy = Policy()
        outputs = [self.call(policy, 20, 20, 0.25, 1, 30) for _ in range(7)]
        self.assertEqual(outputs, [30, 30, 30, 30, 30, 20, 20])

    def test_idle_without_confirmation_sample_shrinks_after_five_observations(self):
        policy = Policy()
        outputs = [self.call(policy, 0, 0, None, 0, 20) for _ in range(6)]
        self.assertEqual(outputs, [20, 20, 20, 20, 20, 10])

    def test_low_load_above_next_tier_budget_does_not_shrink(self):
        policy = Policy()
        outputs = [self.call(policy, 100, 100, 0.2, 1, 50) for _ in range(8)]
        self.assertEqual(outputs, [50] * 8)

    def test_size_10_never_shrinks(self):
        policy = Policy()
        outputs = [self.call(policy, 0, 0, 0.1, 0, 10) for _ in range(8)]
        self.assertEqual(outputs, [10] * 8)

    # 持续过载与瞬时波动

    def test_sustained_pressure_expands_directly_to_50_and_repeats_before_readback(self):
        policy = Policy()
        outputs = [
            self.call(policy, 100, 40, 2.0, pending, 10)
            for pending in (20, 30, 40, 50, 60)
        ]
        self.assertEqual(outputs, [10, 10, 10, 50, 50])

    def test_transient_pressure_resets_streak(self):
        policy = Policy()
        outputs = [
            self.call(policy, 100, 40, 2.0, 30, 10),
            self.call(policy, 100, 40, 2.0, 40, 10),
            self.call(policy, 100, 40, 2.0, 50, 10),
            self.call(policy, 100, 95, 2.0, 55, 10),
            self.call(policy, 100, 40, 2.0, 60, 10),
            self.call(policy, 100, 40, 2.0, 70, 10),
        ]
        self.assertEqual(outputs, [10] * 6)
        self.assertEqual(self.call(policy, 100, 40, 2.0, 80, 10), 50)

    def test_gap_boundary_is_strictly_less_than_90_percent(self):
        no_gap = Policy()
        outputs = [
            self.call(no_gap, 100, 90, 0.6, pending, 10)
            for pending in (20, 30, 40, 50, 60)
        ]
        self.assertEqual(outputs, [10] * 5)

        gap = Policy()
        outputs = [
            self.call(gap, 100, 89, 0.6, pending, 10)
            for pending in (20, 30, 40, 50, 60)
        ]
        self.assertEqual(outputs, [10, 10, 10, 50, 50])

    def test_zero_and_large_rate_boundaries_use_exact_gap_ratio(self):
        zero_no_gap = Policy()
        outputs = [
            self.call(zero_no_gap, 0, 0, 0.2, pending, 10)
            for pending in (20, 30, 40, 50)
        ]
        self.assertEqual(outputs, [10] * 4)

        zero_send_gap = Policy()
        outputs = [
            self.call(zero_send_gap, 0, 5, 0.2, pending, 10)
            for pending in (20, 30, 40, 50)
        ]
        self.assertEqual(outputs, [10] * 4)

        gap = Policy()
        outputs = [
            self.call(gap, 5, 0, 0.2, pending, 10)
            for pending in (20, 30, 40, 50)
        ]
        self.assertEqual(outputs, [10, 10, 10, 50])

        huge = 10 ** 400
        at_ninety_percent = 9 * 10 ** 399
        huge_no_gap = Policy()
        outputs = [
            self.call(huge_no_gap, huge, at_ninety_percent, 0.2, pending, 10)
            for pending in (20, 30, 40, 50, 60)
        ]
        self.assertEqual(outputs, [10] * 5)
        self.assertEqual(
            decide(Policy(), huge, at_ninety_percent, 0.2, 20, 10), 10)

        huge_gap = Policy()
        outputs = [
            self.call(huge_gap, huge, at_ninety_percent - 1, 0.2, pending, 10)
            for pending in (20, 30, 40, 50, 60)
        ]
        self.assertEqual(outputs, [10, 10, 10, 50, 50])

        max_float = sys.float_info.max
        max_no_gap = Policy()
        outputs = [
            self.call(max_no_gap, max_float, max_float, 0.2, pending, 10)
            for pending in (20, 30, 40, 50)
        ]
        self.assertEqual(outputs, [10] * 4)

        max_gap = Policy()
        outputs = [
            self.call(max_gap, max_float, 0.0, 0.2, pending, 10)
            for pending in (20, 30, 40, 50)
        ]
        self.assertEqual(outputs, [10, 10, 10, 50])

    def test_backlog_threshold_boundary_uses_current_size(self):
        policy = Policy()
        outputs = [
            self.call(policy, 100, 40, 2.0, pending, 20)
            for pending in (35, 39, 40, 41, 42)
        ]
        self.assertEqual(outputs, [20, 20, 20, 20, 50])

    # 进块跟得上但 pending 增长 / 高延迟

    def test_throughput_keeps_up_with_pending_growth_and_high_latency_does_not_expand(self):
        policy = Policy()
        outputs = [
            self.call(policy, 100, 95, 3.0, pending, 30)
            for pending in (10, 50, 100, 200, 400, 800)
        ]
        self.assertEqual(outputs, [30] * 6)

    def test_high_latency_alone_never_expands(self):
        policy = Policy()
        outputs = [
            self.call(policy, 50, 50, 5.0, pending, 10)
            for pending in (1, 10, 20, 40, 80, 160)
        ]
        self.assertEqual(outputs, [10] * 6)

    # 仅无效确认与确认样本缺失

    def test_invalid_only_throughput_and_confirmation_sample(self):
        boundary = Policy()
        outputs = [
            self.call(boundary, 100, 90, 0.6, pending, 30)
            for pending in (20, 30, 40, 50, 60)
        ]
        self.assertEqual(outputs, [30] * 5)

        low = Policy()
        outputs = [self.call(low, 20, 20, 0.6, 1, 40) for _ in range(6)]
        self.assertEqual(outputs, [40, 40, 40, 40, 40, 30])

    def test_missing_latency_allows_pressure_expansion(self):
        policy = Policy()
        outputs = [
            self.call(policy, 100, 60, None, pending, 40)
            for pending in (80, 90, 100, 110)
        ]
        self.assertEqual(outputs, [40, 40, 40, 50])

    def test_missing_latency_with_pending_or_draining_does_not_shrink(self):
        non_idle = Policy()
        self.assertEqual(
            [self.call(non_idle, 20, 20, None, 3, 40) for _ in range(8)],
            [40] * 8,
        )
        draining = Policy()
        self.assertEqual(
            [self.call(draining, 0, 0, None, 3, 40) for _ in range(8)],
            [40] * 8,
        )

    def test_zero_latency_sample_differs_from_none(self):
        sample = Policy()
        outputs = [self.call(sample, 20, 20, 0.0, 1, 30) for _ in range(6)]
        self.assertEqual(outputs, [30, 30, 30, 30, 30, 20])

        missing = Policy()
        outputs = [self.call(missing, 20, 20, None, 1, 30) for _ in range(6)]
        self.assertEqual(outputs, [30] * 6)

    # 排空与缩容边界

    def test_stop_sending_with_pending_blocks_shrink_until_drained(self):
        policy = Policy()
        draining = [self.call(policy, 0, 0, 0.5, 3, 40) for _ in range(7)]
        self.assertEqual(draining, [40] * 7)
        after = [self.call(policy, 0, 0, 0.5, 0, 40) for _ in range(5)]
        self.assertEqual(after, [40, 40, 40, 40, 30])

    def test_not_completely_idle_when_blocks_still_arrive_without_sample(self):
        policy = Policy()
        outputs = [self.call(policy, 0, 5, None, 0, 40) for _ in range(8)]
        self.assertEqual(outputs, [40] * 8)

    def test_shrink_interruption_resets_streak(self):
        policy = Policy()
        outputs = [self.call(policy, 20, 20, 0.2, 1, 30) for _ in range(5)]
        outputs.append(self.call(policy, 20, 20, 0.2, 2, 30))
        outputs.extend(self.call(policy, 20, 20, 0.2, 2, 30) for _ in range(6))
        self.assertEqual(outputs, [30] * 10 + [20, 20])

    def test_shrink_load_budget_boundaries(self):
        exact = Policy()
        outputs = [self.call(exact, 45, 45, 0.1, 1, 40) for _ in range(6)]
        self.assertEqual(outputs, [40, 40, 40, 40, 40, 30])

        over_tps = Policy()
        self.assertEqual(
            [self.call(over_tps, 45.1, 45, 0.1, 1, 40) for _ in range(7)],
            [40] * 7,
        )
        over_throughput = Policy()
        self.assertEqual(
            [self.call(over_throughput, 45, 45.1, 0.1, 1, 40) for _ in range(7)],
            [40] * 7,
        )

    def test_shrink_no_gap_boundary_requires_strict_90_percent(self):
        gap = Policy()
        outputs = [self.call(gap, 40, 30, 0.2, 1, 40) for _ in range(7)]
        self.assertEqual(outputs, [40] * 7)
        self.assertEqual(gap._shrink_streak, 0)

        exact = Policy()
        outputs = [self.call(exact, 40, 36, 0.2, 1, 40) for _ in range(6)]
        self.assertEqual(outputs, [40, 40, 40, 40, 40, 30])

    def test_shrink_pending_boundaries(self):
        at_cap = Policy()
        outputs = [self.call(at_cap, 20, 20, 0.1, 5, 30) for _ in range(6)]
        self.assertEqual(outputs, [30, 30, 30, 30, 30, 20])

        above_cap = Policy()
        self.assertEqual(
            [self.call(above_cap, 20, 20, 0.1, 6, 30) for _ in range(8)],
            [30] * 8,
        )
        growing = Policy()
        outputs = [
            self.call(growing, 20, 20, 0.1, pending, 30)
            for pending in (1, 2, 3, 4, 5, 5)
        ]
        self.assertEqual(outputs, [30] * 6)

    def test_all_sizes_are_legal_and_expand_to_50(self):
        for size in SIZES:
            policy = Policy()
            low = [self.call(policy, 10, 10, 0.1, 1, size) for _ in range(6)]
            target = size - 10 if size > 10 else 10
            self.assertEqual(low, [size] * 5 + [target], size)

            high = Policy()
            base = 2 * size
            outputs = [
                self.call(high, 100, 40, 2.0, base + i * 10, size)
                for i in range(4)
            ]
            self.assertEqual(outputs, [size, size, size, 50], size)

    # 相同输入与调用次数

    def test_identical_input_is_a_new_observation_each_call(self):
        low = Policy()
        outputs = [self.call(low, 20, 20, 0.2, 1, 30) for _ in range(6)]
        self.assertEqual(outputs, [30, 30, 30, 30, 30, 20])

        overload = Policy()
        outputs = [self.call(overload, 100, 40, 2.0, 100, 10) for _ in range(8)]
        self.assertEqual(outputs, [10] * 8)

    # 回读、未生效建议与冷却

    def test_unapplied_suggestion_does_not_start_cooldown(self):
        policy = Policy()
        outputs = [
            self.call(policy, 100, 40, 2.0, 40, 20),
            self.call(policy, 100, 40, 2.0, 50, 20),
            self.call(policy, 100, 40, 2.0, 60, 20),
            self.call(policy, 100, 40, 2.0, 70, 20),
        ]
        outputs.extend(self.call(policy, 10, 10, 0.2, 1, 20) for _ in range(5))
        self.assertEqual(outputs, [20, 20, 20, 50, 20, 20, 20, 20, 10])

    def test_readback_change_clears_evidence_and_cooldown_counts_calls(self):
        policy = Policy()
        self.assertEqual(self.call(policy, 100, 40, 2.0, 30, 10), 10)
        self.assertEqual(self.call(policy, 100, 40, 2.0, 40, 10), 10)
        self.assertEqual(self.call(policy, 100, 40, 2.0, 50, 10), 10)
        self.assertEqual(self.call(policy, 100, 40, 2.0, 60, 30), 30)
        self.assertEqual(policy._pressure_streak, 0)
        self.assertEqual(policy._shrink_streak, 0)
        self.assertEqual(policy._cooldown_remaining, 5)
        self.assertEqual(policy._prev_pending, 60)

        blocked = []
        for step in range(1, 6):
            blocked.append(self.call(policy, 100, 40, 2.0, 60 + step * 10, 30))
            if step == 1:
                self.assertEqual(policy._pressure_streak, 1)
        self.assertEqual(blocked, [30] * 5)
        self.assertEqual(policy._cooldown_remaining, 0)
        self.assertEqual(self.call(policy, 100, 40, 2.0, 120, 30), 50)

    def test_readback_change_during_cooldown_restarts_cooldown(self):
        policy = Policy()
        self.call(policy, 100, 40, 2.0, 30, 10)
        self.call(policy, 100, 40, 2.0, 40, 10)
        self.call(policy, 100, 40, 2.0, 50, 10)
        self.call(policy, 100, 40, 2.0, 60, 30)
        self.call(policy, 100, 40, 2.0, 70, 30)
        self.assertEqual(policy._cooldown_remaining, 4)
        self.assertEqual(policy._pressure_streak, 1)

        self.assertEqual(self.call(policy, 100, 40, 2.0, 80, 40), 40)
        self.assertEqual(policy._cooldown_remaining, 5)
        self.assertEqual(policy._pressure_streak, 0)

        blocked = [
            self.call(policy, 100, 40, 2.0, 80 + step * 10, 40)
            for step in range(1, 6)
        ]
        self.assertEqual(blocked, [40] * 5)
        self.assertEqual(policy._cooldown_remaining, 0)
        self.assertEqual(self.call(policy, 100, 40, 2.0, 140, 40), 50)

    def test_readback_change_then_five_cooled_calls_before_shrink(self):
        policy = Policy()
        self.assertEqual(self.call(policy, 20, 20, 0.2, 1, 50), 50)
        self.assertEqual(self.call(policy, 20, 20, 0.2, 1, 40), 40)
        outputs = [self.call(policy, 20, 20, 0.2, 1, 40) for _ in range(6)]
        self.assertEqual(outputs, [40, 40, 40, 40, 40, 30])

    # reset 与新实例

    def test_reset_clears_all_history_and_replay_matches_new_instance(self):
        policy = Policy()
        first = self.replay(policy)
        self.assertEqual(first[:6], [10, 10, 10, 50, 50, 50])
        self.assertEqual(first[11], 40)
        self.assertEqual(first[18], 30)
        self.assertEqual(first[21], 30)
        self.assertEqual(first[-1], 20)

        params = dict(policy.params)
        policy.reset()
        self.assertEqual(policy.params, params)
        self.assertIsNone(policy._last_size)
        self.assertIsNone(policy._prev_pending)
        self.assertEqual(policy._pressure_streak, 0)
        self.assertEqual(policy._shrink_streak, 0)
        self.assertEqual(policy._cooldown_remaining, 0)

        second = self.replay(policy)
        fresh = self.replay(Policy())
        self.assertEqual(first, second)
        self.assertEqual(first, fresh)

    def test_reset_mid_pressure_streak_clears_state_and_replay_matches_new_instance(self):
        policy = Policy()
        outputs = [
            self.call(policy, 100, 40, 2.0, pending, 10)
            for pending in (20, 30, 40)
        ]
        self.assertEqual(outputs, [10, 10, 10])
        self.assertEqual(policy._last_size, 10)
        self.assertEqual(policy._prev_pending, 40)
        self.assertEqual(policy._pressure_streak, 2)
        self.assertEqual(policy._cooldown_remaining, 0)

        params = dict(policy.params)
        policy.reset()
        self.assertEqual(policy.params, params)
        self.assertIsNone(policy._last_size)
        self.assertIsNone(policy._prev_pending)
        self.assertEqual(policy._pressure_streak, 0)
        self.assertEqual(policy._shrink_streak, 0)
        self.assertEqual(policy._cooldown_remaining, 0)
        self.assertEqual(self.replay(policy), self.replay(Policy()))

    def test_reset_during_cooldown_clears_shrink_streak_and_replay_matches_new_instance(self):
        policy = Policy()
        for pending in (20, 30, 40, 50):
            self.call(policy, 100, 40, 2.0, pending, 10)
        self.assertEqual(self.call(policy, 100, 40, 2.0, 60, 30), 30)
        self.assertEqual(self.call(policy, 20, 20, 0.2, 1, 30), 30)
        self.assertEqual(policy._last_size, 30)
        self.assertEqual(policy._prev_pending, 1)
        self.assertEqual(policy._pressure_streak, 0)
        self.assertEqual(policy._shrink_streak, 1)
        self.assertEqual(policy._cooldown_remaining, 4)

        params = dict(policy.params)
        policy.reset()
        self.assertEqual(policy.params, params)
        self.assertIsNone(policy._last_size)
        self.assertIsNone(policy._prev_pending)
        self.assertEqual(policy._pressure_streak, 0)
        self.assertEqual(policy._shrink_streak, 0)
        self.assertEqual(policy._cooldown_remaining, 0)
        self.assertEqual(self.replay(policy), self.replay(Policy()))

    def test_instances_are_isolated(self):
        used, unused = Policy(), Policy()
        self.replay(used)
        self.assertEqual(self.replay(unused), self.replay(Policy()))

        first, second = Policy(), Policy()
        first_outputs = [
            self.call(first, 100, 40, 2.0, 20 + step * 10, 10)
            for step in range(7)
        ]
        second_outputs = [
            self.call(second, 20, 20, 0.2, 1, 30)
            for _ in range(7)
        ]
        self.assertEqual(first_outputs, [10, 10, 10, 50, 50, 50, 50])
        self.assertEqual(second_outputs, [30, 30, 30, 30, 30, 20, 20])

    # 参数加载

    def test_params_are_loaded_once_relative_to_version_file(self):
        expected = {
            "gap_ratio": 0.90,
            "pressure_confirmations": 3,
            "shrink_confirmations": 5,
            "cooldown_calls": 5,
            "backlog_blocks": 2.0,
            "shrink_fill_budget_per_size": 1.5,
            "shrink_max_pending": 5,
        }
        with patch("json.loads", wraps=json.loads) as loads:
            policy = Policy()
            policy.reset()
            self.call(policy, 20, 20, 0.2, 1, 30)
        self.assertEqual(loads.call_count, 1)
        self.assertEqual(policy.params, expected)
        source = Path(policy_module.__file__).resolve()
        self.assertEqual(source.parent.name, "v001")
        self.assertTrue(source.with_name("params.json").is_file())

    def test_params_load_from_other_working_directory(self):
        source = Path(policy_module.__file__).resolve()
        expected = json.loads(source.with_name("params.json").read_text(encoding="utf-8-sig"))
        old_cwd = os.getcwd()
        with tempfile.TemporaryDirectory() as tmp:
            os.chdir(tmp)
            try:
                policy = Policy()
                self.assertEqual(policy.params, expected)
                self.assertEqual(os.listdir(tmp), [])
                outputs = [
                    self.call(policy, 100, 40, 2.0, pending, 10)
                    for pending in (20, 30, 40, 50)
                ]
                self.assertEqual(outputs, [10, 10, 10, 50])
            finally:
                os.chdir(old_cwd)

    # 包装层

    def test_wrapper_monitoring_missing_does_not_call_policy(self):
        policy = Mock()
        policy.select_block_size.return_value = 50
        with self.assertLogs("algorithms.interface"):
            self.assertEqual(decide(policy, 110, None, 0.4, 12, 20, monitoring_ok=False), 20)
        with self.assertLogs("algorithms.interface"):
            self.assertEqual(decide(policy, 100, 80, None, 40, 30, monitoring_ok=False), 30)
        with self.assertLogs("algorithms.interface"):
            self.assertEqual(decide(policy, 110, None, 0.4, 12, 20), 20)
        policy.select_block_size.assert_not_called()


if __name__ == "__main__":
    unittest.main()
