# 2 号策略 · 自适应区块容量

**本次推荐给组长实测的入口为 `strategy_2.v001`。** 按总进块吞吐优先，200 TPS 两轮均值为 168.69 TPS，比固定 10 笔的 144.69 TPS 高 16.6%。在 300 TPS 下未超过固定组，也没有证明饱和点推迟。两版本在实测高负载下的建议相同，得分差异不能归因于算法逻辑。

新增的 `strategy_2.v002` 在 100 TPS 下避免了一次不必要的扩容，平均确认时间由原版的 213 毫秒降至 115 毫秒，固定组为 95 毫秒。

[查看完整结果、反序复验与选版依据](results/README.md) · [复现步骤](lab/README.md) · [策略代码](v001/policy.py)

![排序节点限制为 0.15 核时的吞吐与确认延迟](results/comparison.svg)

## 两版算法

在限制排序节点 CPU 的场景下，比较从每块 10 笔起步的自适应策略与固定 10 笔。想验证的是，减少高峰时要生成的区块数量，能否抵消等待凑块和配置变更的开销。

| 平台入口 | 决策特点 | 说明 |
|---|---|---|
| `fixed` | 保持实际容量，实验初始值 10 笔 | [公共基线](../fixed.py) |
| `strategy_2.v001` | 原策略按发送速率选择五档容量，积压严重时直接升到 50 | [设计与参数](v001/design.md) |
| `strategy_2.v002` | 高输入或积压增长时直接升到 50，低输入有确认后再缩，停发时暂停切换 | [设计与参数](v002/design.md) |

## 离线验收

在仓库根目录运行，使用 Python 3.10 及以上版本，无需 Docker。前两行使用组长的测试，第三行检查两版策略与计量逻辑，最后一行复核已提交的实测数据。

```powershell
python -B main.py test strategy_2.v001
python -B main.py test strategy_2.v002
python -B -m unittest algorithms.strategy_2.v001.test_policy algorithms.strategy_2.v002.test_policy algorithms.strategy_2.lab.test_metrics
python -B -m algorithms.strategy_2.lab.verify
```

平台按[接口 v1](../../docs/算法接口规范.md)加载具体版本。每次试验创建独立实例并调用 `reset()`。每个版本只读取自身目录下的 `params.json`，改变参数或逻辑时按[开发约定](../../docs/算法开发说明.md)新建版本并更新[变更记录](CHANGELOG.md)。

## 评价条件

按[组长说明](../../docs/写给算法同学.md)，实时决策使用最近完整窗口的观测，最终比较使用从试验起点到末笔业务进块的全程时间。有效、无效业务交易都按 ID 去重计入，排除配置交易。确认延迟对已确认样本求平均，另报覆盖率与超时。较低的确认覆盖率可能掩盖仍未收到结果的慢请求。

离线测试只检查决策、接口和统计一致性。个人实链对照使用同一台 WSL2 主机，排序节点限制为 0.15 核，真实 Fabric 2.2.15 和 Caliper 0.5.0 使用原生 Linux 进程。初始区块容量均为 10 笔，超时 4 秒。组长的 Docker 环境需要独立复测。见[计划与恢复记录](lab/plan.md)和[复现方法](lab/README.md)。
