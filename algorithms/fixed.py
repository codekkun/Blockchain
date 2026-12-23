"""共享固定容量基线，无版本参数，保持链上回读值。"""


class Policy:
    def reset(self):
        pass

    def select_block_size(self, current_tps, throughput, latency, pending_tx, current_size) -> int:
        return current_size
