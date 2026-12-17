# FedChain 自适应区块容量实验

课程组 Cui 分支。先看 [实验图表](fabric22/adaptive/实验图表.pdf) 和 [修订版报告](fabric22/adaptive/FedChain%20自适应区块容量实验报告（修订版）.docx)。

## 如何读数据

- [固定容量对照](fabric22/repeat-trials.csv) 参考论文 Figure 7 的五档输入速率与五档容量。采用 fixed-rate 控制输入，原仓库默认使用 fixed-load。结果为本机测量，未完整重现原论文的饱和点。
- [自适应方法](fabric22/adaptive/方法说明.md) 与 [控制器](fabric22/adaptive2.py)。每轮 75 秒，每 15 秒切换负载，五种策略各跑三种顺序。
- adaptive 目录的 trials.csv 和 stages.csv 为探索阶段。汇报优先使用 [验证轮次](fabric22/adaptive/validation-trials.csv) 和 [分负载数据](fabric22/adaptive/validation-stages.csv)。总吞吐量包含失败交易，有效吞吐量只统计通过验证的交易。实验模拟模型上传，未运行模型训练。

![实验对比](fabric22/adaptive/01-overview.png)

## 复跑新实验

参见[实验结果与后续计划](docs/FedChain实验结果与后续计划.md)和[实验操作说明](experiments/README.md)。从仓库根目录执行以下命令即可在独立的本机 Fabric 网络上完成固定容量短测。

~~~powershell
npm --prefix .deps/caliper ci --no-audit --no-fund
python experiments/lab.py up
python experiments/run.py fixed check-fixed --seed 42
python experiments/report.py runs/check-fixed
python experiments/lab.py stop
~~~

新实验自动生成证书和连接配置，按交易 ID 对账，输出在本地 `runs/`。下方流程保留给需要复原历史部署的读者。

## 历史代码范围与环境

历史目录保存核心代码、配置及汇总结果。阅读结果无需启动链。完整复原旧实验需另外准备环境。

1. 参考 [环境记录](fabric22/README.md)，准备 Docker 和 [Fabric Samples release-2.2](https://github.com/hyperledger/fabric-samples/tree/release-2.2)，合入 [FedChain 源码](https://github.com/nju-websoft/FedChain/tree/eb62d9f6d51e09b8818fc4520b5d0f9d88b7a126) 的 on-chain 内容，最后覆盖本分支 fabric22/fabric-samples 中的实验文件。保留上游许可。排除重复定义的 similarity_calculation.go。
2. 在 .deps/caliper 下运行 npm ci。需另备 Fabric 2.2.15、CA 1.5.7、Go、Python 和 PowerShell，重新编译链码和 builder，生成本机组织证书，更新 local.yaml 中的私钥文件路径。
3. bench.ps1、repeat.ps1 对应固定容量测试，prep-adaptive.ps1 和 adaptive2.py 对应动态负载。运行前检查路径、容器名与端口。逐笔日志及账本未上传，重新汇总需要重新采集。绘图脚本使用 Windows 微软雅黑字体。
