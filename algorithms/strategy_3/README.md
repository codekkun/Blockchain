# 策略 3

成员 3 的独立策略目录。当前入口为 `strategy_3.v001`，实现位于 `v001/`。

## 当前版本

- `v001`：趋势反馈＋滞回首版，仅离线开发与行为测试，尚未在真实链上评测。

## 目录约定

- `v001/policy.py`：`Policy` 类，提供 `reset()` 与 `select_block_size(...)`。
- `v001/params.json`：本版本参数，由 `policy.py` 按自身文件相对路径加载一次。
- `v001/design.md`：原理、决策顺序、参数单位与依据、局限。
- `v001/test_policy.py`：行为测试（仅标准库 `unittest`）。

## 运行测试

在仓库根目录执行：

```text
python -B main.py test strategy_3.v001
python -B -m unittest algorithms.strategy_3.v001.test_policy -v
```

已发布版本目录不可覆盖；实现或参数变化应新建 `v002` 等版本目录。
