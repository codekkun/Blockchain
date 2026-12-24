# strategy_1 · FedChain 自适应区块容量策略

成员 1 策略目录，首版入口 `strategy_1.v001`，适配 FedChainFresh 接口 v1。

[v001 设计说明](v001/design.md) · [版本记录](CHANGELOG.md)

在项目根目录运行以下命令完成离线验收：

```powershell
python -B main.py test strategy_1.v001
python -B -m unittest algorithms.strategy_1.v001.test_policy -v
```
