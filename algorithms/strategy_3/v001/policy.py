"""策略3 v001：趋势反馈＋滞回的离线容量建议。"""
from fractions import Fraction
import json
from pathlib import Path

from algorithms.interface import SIZES

_STEP = 10
_PARAMS_PATH = Path(__file__).resolve().with_name("params.json")


class Policy:
    def __init__(self):
        self.params = json.loads(_PARAMS_PATH.read_text(encoding="utf-8-sig"))
        self._gap_ratio = Fraction(str(self.params["gap_ratio"]))
        self.reset()

    def reset(self):
        self._last_size = None
        self._prev_pending = None
        self._pressure_streak = 0
        self._shrink_streak = 0
        self._cooldown_remaining = 0

    def select_block_size(self, current_tps, throughput, latency, pending_tx, current_size) -> int:
        params = self.params
        previous_pending = self._prev_pending

        if self._last_size is not None and current_size != self._last_size:
            self._last_size = current_size
            self._pressure_streak = 0
            self._shrink_streak = 0
            self._prev_pending = pending_tx
            self._cooldown_remaining = int(params["cooldown_calls"])
            return current_size

        self._last_size = current_size
        pressure = self._is_pressure(
            self._gap_ratio, params, current_tps, throughput, pending_tx, current_size,
            previous_pending)
        shrink = self._is_shrink(
            self._gap_ratio, params, current_tps, throughput, latency, pending_tx, current_size,
            previous_pending)

        if pressure:
            self._pressure_streak += 1
        else:
            self._pressure_streak = 0
        if shrink:
            self._shrink_streak += 1
        else:
            self._shrink_streak = 0
        self._prev_pending = pending_tx

        if self._cooldown_remaining > 0:
            self._cooldown_remaining -= 1
            return current_size

        if self._pressure_streak >= int(params["pressure_confirmations"]):
            return 50
        if (self._shrink_streak >= int(params["shrink_confirmations"])
                and current_size > min(SIZES)):
            return current_size - _STEP
        return current_size

    @staticmethod
    def _has_gap(gap_ratio, current_tps, throughput):
        return Fraction(throughput) < Fraction(current_tps) * gap_ratio

    @staticmethod
    def _is_pressure(gap_ratio, params, current_tps, throughput, pending_tx, current_size,
                     previous_pending):
        gap = Policy._has_gap(gap_ratio, current_tps, throughput)
        pending_rising = previous_pending is not None and pending_tx > previous_pending
        backlog = pending_tx >= float(params["backlog_blocks"]) * current_size
        return gap and pending_rising and backlog

    @staticmethod
    def _is_shrink(gap_ratio, params, current_tps, throughput, latency, pending_tx, current_size,
                   previous_pending):
        next_size = current_size - _STEP
        if next_size not in SIZES:
            return False
        draining = current_tps == 0 and pending_tx > 0
        completely_idle = current_tps == 0 and throughput == 0 and pending_tx == 0
        has_confirmation_or_idle = latency is not None or completely_idle
        pending_non_growing = previous_pending is not None and pending_tx <= previous_pending
        pending_low = pending_tx <= int(params["shrink_max_pending"])
        fill_budget = float(params["shrink_fill_budget_per_size"]) * next_size
        low_load = current_tps <= fill_budget and throughput <= fill_budget
        no_gap = not Policy._has_gap(gap_ratio, current_tps, throughput)
        return (not draining and has_confirmation_or_idle and pending_non_growing
                and pending_low and low_load and no_gap)
