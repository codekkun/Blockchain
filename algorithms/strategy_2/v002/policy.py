"""策略 2 v002，按高输入和持续进块缺口扩容，排空期保持容量。"""
import json
from pathlib import Path


_PARAMS = json.loads(Path(__file__).with_name("params.json").read_text(encoding="utf-8-sig"))


class Policy:
    def __init__(self):
        self.reset()

    def reset(self):
        self._size = None
        self._last_pending = None
        self._deficit = False
        self._quiet = 0

    def select_block_size(self, current_tps, throughput, latency, pending_tx, current_size) -> int:
        # 回读发生变化时重新观察，旧容量的数据不能直接作为新容量的连续样本。
        if current_size != self._size:
            self.reset()
            self._size = current_size

        if current_tps == 0:
            self.reset()
            return current_size

        deficit = throughput < _PARAMS["min_output_ratio"] * current_tps
        growing = (deficit and self._deficit and pending_tx > self._last_pending
                   and pending_tx >= current_size)
        severe = deficit and pending_tx >= max(_PARAMS["backlog_blocks"] * current_size,
                                                _PARAMS["backlog_seconds"] * current_tps)
        self._deficit = deficit
        self._last_pending = pending_tx

        if current_tps >= _PARAMS["high_tps"] or severe or growing:
            self._quiet = 0
            return 50

        # 只有持续轻载且确认可用才缩容。未终态请求可能仍在等待回执。
        quiet = (current_tps <= _PARAMS["low_tps"] and not deficit
                 and pending_tx < current_size and latency is not None)
        self._quiet = self._quiet + 1 if quiet else 0
        return 10 if self._quiet >= _PARAMS["quiet_windows"] else current_size
