# 策略实验目录

成员编号尚待确认，独立分支暂用 `strategy_1.v001`。团队接收前须核对实际编号，避免覆盖其他成员版本。旧版 `algorithms/strategy_2.py` 是独立工作。

[v001 设计说明](v001/design.md) · [版本记录](CHANGELOG.md)

在 KUN 验收目录放入本目录后运行以下命令。

```powershell
python -B main.py test strategy_1.v001
python -B -m unittest algorithms.strategy_1.v001.test_policy -v
```
