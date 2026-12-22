"""FedChain Policy v1 · 策略 2：按流量选容量，积压时快速扩容。"""

SIZES = (10, 20, 30, 40, 50)
FILL_SECONDS = 0.20
SHRINK_SECONDS = 0.25
MIN_OUTPUT_RATIO = 0.90
BACKLOG_SECONDS = 0.50
SLOW_SECONDS = 0.50


def _capacity(tps, seconds):
    """选择能容纳这段时间来量的最小档位，超过上限时取 50。"""
    return next((size for size in SIZES if tps <= size / seconds), SIZES[-1])


class Policy:
    def __init__(self):
        self.reset()

    def reset(self):
        self._lower_candidate = None
        self._lower_hits = 0

    def select_block_size(self, current_tps, throughput, latency, pending_tx, current_size) -> int:
        """只用平台在本轮提供的观测。latency 为平均确认秒数，None 表示无样本。"""
        # 未终态数包含在途交易。只有总提交也跟不上时才触发应急扩容。
        under_pressure = (throughput < MIN_OUTPUT_RATIO * current_tps
                          and pending_tx >= max(2 * current_size, BACKLOG_SECONDS * current_tps))
        target = SIZES[-1] if under_pressure else _capacity(current_tps, FILL_SECONDS)

        # 永远按平台回读判断，不能假定上次建议已生效。
        lower = _capacity(current_tps, SHRINK_SECONDS)
        can_shrink = (target < current_size and lower < current_size
                      and pending_tx < current_size
                      and (latency is not None or pending_tx == 0))
        if not can_shrink:
            self._lower_candidate = None
            self._lower_hits = 0
            return max(current_size, target)

        # 连续提出同一降档建议才执行。轻载、积压少但已有慢确认时少等一次。
        candidate = (current_size, lower)
        if candidate != self._lower_candidate:
            self._lower_candidate = candidate
            self._lower_hits = 0
        self._lower_hits += 1
        required = 2 if latency is not None and latency >= SLOW_SECONDS else 3
        return lower if self._lower_hits >= required else current_size
