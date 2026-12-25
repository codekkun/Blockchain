"""Policy v1. Only the five measurements and the policy's own history are used."""

import json
from pathlib import Path

PARAMS = json.loads(Path(__file__).with_name("params.json").read_text(encoding="utf8"))


class Policy:
    def __init__(self):
        self.reset()

    def reset(self):
        self.previous = None
        self.active = None
        self.age = 0
        self.quiet = 0

    def select_block_size(self, current_tps, throughput, latency, pending_tx, current_size) -> int:
        p = PARAMS
        if current_size != self.active:
            self.active = current_size
            self.age = self.quiet = 0
        self.age += 1
        rising = self.previous is not None and pending_tx > self.previous
        self.previous = pending_tx
        behind = throughput < p["output_ratio"] * current_tps
        slow = latency is None or latency >= p["slow_seconds"]
        high = current_tps * p["small_block_seconds"] >= 10
        pressure = behind and rising and pending_tx >= 2 * current_size
        if current_tps > 0 and (high or pressure or (slow and pending_tx > 2 * current_size and behind)):
            self.quiet = 0
            return 50

        # A stopped source can still have outstanding submissions or a partial block.
        if (
            current_tps == 0
            or current_tps > p["low_tps"]
            or throughput > p["low_tps"]
            or behind
            or pending_tx >= current_size
            or (latency is None and pending_tx)
        ):
            self.quiet = 0
            return current_size

        self.quiet += 1
        if self.age >= p["hold_samples"] and self.quiet >= p["low_samples"]:
            return 10
        return current_size
