"""复制到个人版本的 policy.py。公共模板本身不依赖参数文件。"""
import json
from pathlib import Path


class Policy:
    def reset(self):
        # 每轮重置历史。个人版本必须提供同目录 params.json。
        source = Path(__file__)
        self.params = (json.loads(source.with_name("params.json").read_text(encoding="utf-8-sig"))
                       if source.name == "policy.py" else {})

    def select_block_size(self, current_tps, throughput, latency, pending_tx, current_size) -> int:
        return current_size
