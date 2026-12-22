# FedChain · 模型版本登记的区块容量实验

**本分支的 Local-Rate 实验**　[20 轮结果和后续计划](docs/FedChain实验结果与后续计划.md) · [审计数据与复现命令](docs/results/local-rate-01/README.md) · [实验前方案](docs/plans/local-rate-01.md)。本分支在排序节点内部调整切块时机。下文的课程报告和演示记录较早的外部控制器实验。

设想 100 家机构各自训练模型，训练结束后把模型编号和存放地址登记到一条共享账本上。区块链会把多笔登记打包成块。高峰时每块装得太少容易积压，平峰时等太久又会拖慢确认。同一机构连续提交两个版本，两笔交易都进了区块，也可能只有一笔更新了状态。

这个项目使用真实 Hyperledger Fabric 网络和合成的模型信息。我们从 [FedChain 组内同步训练](https://www.vldb.org/pvldb/vol17/p966-hu.pdf#page=5)和[图 7 的区块打包实验](https://www.vldb.org/pvldb/vol17/p966-hu.pdf#page=11)出发，研究训练节点集中登记时是否值得动态调整。

[单文件离线演示](docs/FedChain-Lab.html)　·　[研究报告](docs/FedChain-Report.pdf)　·　[答辩指南](docs/FedChain-Defense.pdf)　·　[原 dev 版本评审](docs/FedChain-dev-review.md)

在 GitHub 打开单文件演示后，点击下载原文件，再用浏览器打开。更新演示源码后可执行 `python experiments/build_demo.py --check --standalone docs/FedChain-Lab.html` 重新生成。

## 课堂演示 · 平时要快，高峰要跟得上

**平峰更快，高峰有代价。** 24 轮实验中，按 200 毫秒回执要求筛选，双档策略 Dual 在八组中领先。把固定 50 笔的打包超时再缩短后，独立复测 9 轮，结果改变了。固定超时 50 毫秒的平峰回执 P95 中位数为 **160 毫秒**，高峰 12,000 笔全部按时。Dual 的 P95 为 **126 毫秒**，缩短 21.25%，高峰 **10,921 笔按时（91.0%）**。按复测结果，200 毫秒要求下选固定，150 毫秒要求下只有 Dual 入围。两个时间要求均在实验前写入方案，来自课堂设定。

**演示用一分钟**　打开 `demo/index.html`，先点“不限”，再对比“200”和“300”。每次变化只对同一批实测数据重新筛选。再点“固定超时再缩短”，看更有竞争力的固定配置。最后在“聚合前的 100 个节点”观察八组实验中有多少本轮候选版本曾及时写入。

**相对原版动态算法的改进**　八组实验中，Dual 三轮分别比 V1 多完成 285、206、128 笔按时登记。619 笔差额中，少了 490 笔版本冲突、49 笔未进块和 80 笔生效但逾期。两种策略都使用过去的请求计数，Dual 同时改变了触发规则和打包参数。

[短超时复测](docs/results/short-01/README.md)　·　[八种配置与复核方法](docs/results/rush-01/README.md)　·　[实验前方案](docs/plans/rush-01.md)　·　[逐轮成绩](docs/results/rush-01/scores.csv)　·　[全部预算区间](docs/results/rush-01/ranges.csv)

## 前期研究 · 高峰之间保留多少容量

1. **高峰结束后，要不要立即缩小区块？** 我们在原有直接扩容策略 V1 上增加了一个规则，负载短暂回落时先保留每块 30 笔的上限，再观察下一个高峰。
2. **给定确认时限和回执预算，实际选哪种配置？** 在三类负载下将新策略与五个对照配对运行，逐笔统计真正按时生效的登记，并单独验证停止发压对最后一个区块的影响。

**结论**　短峰反复出现时，暂时保留容量能改善旧策略。若只选实验中按时登记最多且回执达标的方案，三个场景都选出固定配置。最后几笔是否有人接着提交，也会影响排名。

[课程报告 PDF](docs/FedChain-Report.pdf)　·　[可编辑报告](docs/课程研究报告.md)　·　[三页答辩提词 PDF](docs/FedChain-Defense.pdf)　·　[答辩与演示指南](docs/答辩指南.md)　·　[建网和复现说明](experiments/RESERVE.md)　·　[自动测试](https://github.com/codekkun/Blockchain/actions/workflows/verify.yml?query=branch%3Acodex%2Ffedchain-lab)

## 直接看演示

[下载本分支 ZIP](https://github.com/codekkun/Blockchain/archive/refs/heads/codex/fedchain-lab.zip)，解压后用现代浏览器打开 **`demo/index.html`**。保留整个 `demo` 文件夹即可离线使用，也可用下面的命令生成单文件。GitHub 代码页只展示源文件。

| 在页面里操作 | 可以核对什么 |
|:---|:---|
| 课堂演示 | 切换 24 轮升峰实验和 9 轮短超时对照，改变平峰回执上限。查看八组实验中每个模拟节点的本轮最终登记 |
| 策略对比 | 改变高峰形态、生效期限和低负载成功回执 P95 上限，查看逐轮数据与入选策略，导出当前场景 CSV |
| 负载回放 | 选择同步短峰第 1 次重复，第 35 秒比较 Grace-30 与 V1 的容量。点击配置生效时刻查看实测切换过程 |
| 交易核验 | 找到 V1 组模拟机构 org21 在第 11.200 秒发出的交易，查看读版本过期后为什么账本状态没有改变 |
| 尾块对照 | 切换 30 或 50 笔上限、4 秒或 200 毫秒超时，对比停发和续发两秒的结果 |
| 实链短测 | 检查每一个数据块实际装了多少笔，并比对两个组织的 Peer 查询到的当前与前驱模型标识。可导入本地短测 |
| 研究方法 | 查看系统流程、指标定义、试验边界与复核命令 |

## 实验结果

![三种负载下的一秒内有效吞吐量和延迟约束](docs/results/reserve-01/choices.svg)

### 固定主要比较，再看其他条件

主实验 `reserve-01` 从[实验前提交的版本](https://github.com/codekkun/Blockchain/tree/5680e5a99587fbefb5a802283d7b885628d4eb33)采集。每批新建一条链，六种策略按平衡次序执行。三类负载各重复六次，共 108 轮，含预热 **1,566,000 笔请求**。按实际发送时刻确定每轮 90 秒观测样本。每笔从调用开始到 Org1 观察到有效提交不超过一秒才计入分子。

同步短峰中，Grace-30 和 V1 各发出 81,000 笔，分别有 79,824 和 77,087 笔按时生效。六次配对差全为正，平均每秒多 **5.07 笔**（相对增加 3.55%）。其中 2,610 笔净增量出现在第二、第三个高峰各自的前五秒。错峰短峰中每秒多 2.61 笔，连续长峰中每秒少 0.23 笔。短峰的优势没有延伸到所有负载。

**策略选择**　六次重复内，低负载时成功回执耗时的第 95 百分位数至少五次不超过 400 毫秒，再按未舍入的按时登记数排序。400 毫秒为课程演示预算。同步短峰由固定 30 笔入选，平均每秒 149.89 笔。错峰短峰和连续长峰由固定 50 笔、200 毫秒超时入选，分别为 149.94 和 150.00 笔。同步短峰中两种固定配置六轮仅相差 5 笔。

[主实验预案](docs/plans/reserve-01.md)　·　[逐笔及汇总数据](docs/results/reserve-01/README.md)　·　[配对差图](docs/results/reserve-01/paired.svg)　·　[第 1 次同步短峰回放图](docs/results/reserve-01/timeline.svg)

### 停发条件能改变结论吗

补充实验 `drain-01` 是对早期结果的独立跟进。每轮只比较同样的 900 笔登记，续发组随后多发的 200 笔全部排除在评分之外。八种组合各重复八次，共 89,600 笔请求、57,600 笔计分。每块 30 笔、超时 4 秒时，停发组各轮最后 10 笔均逾期，续发组全部按时。前 890 笔不受影响。将超时改为 200 毫秒后，两组最后 10 笔均按时生效。

[补充方案](docs/plans/drain-01.md)　·　[配对记录及图表](docs/results/drain-01/README.md)　·　[独立短测样本](docs/results/switch-demo/README.md)

## 怎样验证

### 无需运行区块链

在项目根目录使用 Python 3.10 或更新版本。Linux 下可将 `python` 换为 `python3`。不需要第三方 Python 包。

~~~bash
python experiments/compare_study.py --check
python experiments/replay_study.py --batch reserve-01-waves-r1
python experiments/replay_study.py
python experiments/drain.py check
python experiments/rush_results.py
python experiments/rush_results.py --challenge
python experiments/clock_check.py
python experiments/clock_check.py docs/results/drain-01
python experiments/plot_study.py --check
python experiments/build_demo.py --check --standalone runs/FedChain-Lab.html
~~~

第一条重算策略排名和配对结果。随后可以只重放一个批次，或逐笔重放全部主实验与补充实验。两次时钟诊断检查日志时间倒退记录和采集时钟。最后核对四张图表和演示数据，生成独立 HTML。

### 在本地 Fabric 网络里运行

使用 x86_64 Linux 或 WSL2 普通用户，在 Linux 文件系统中检出代码。首次准备要下载固定版本的工具和依赖，建议先阅读[环境要求和端口说明](experiments/RESERVE.md)。

~~~bash
git clone --branch codex/fedchain-lab https://github.com/codekkun/Blockchain.git
cd Blockchain
bash experiments/linux.sh setup
bash experiments/linux.sh check
bash experiments/linux.sh quick.py --org org21
~~~

短测独立部署两个组织的 Peer 和一个排序节点。18 秒内计划发送 1,800 笔请求，执行两次配置切换，结束后逐笔对账，再查询两个节点中的模型记录。部署、编译和验收另需时间。将终端打印的 `short-replay.json` 导入“实链短测”即可。正式实验耗时较长，详见[日程、恢复和导出](experiments/RESERVE.md)。

## 项目实现与范围

| 部分 | 实现 |
|:---|:---|
| 合约 | [登记接口](fabric22/fabric-samples/chaincode/fedchain/go/contracts.go)沿用 FedChain 模型元数据结构，补充初始化、读写和序列化错误处理，[测试](fabric22/fabric-samples/chaincode/fedchain/go/clients_test.go)核对前驱与失败行为 |
| 负载与控制 | [请求生成](experiments/workload.js)、[发送相位](experiments/pace.js)、[在线控制](experiments/feedback.py)、[主实验](experiments/study.py)、[停发对照](experiments/drain.py)、[升峰与短超时](experiments/rush.py) |
| 采集与复核 | [原生网络](experiments/native.py)、[实链短测](experiments/quick.py)、[请求对账](experiments/audit.py)、[逐笔重放](experiments/replay_study.py)、[统计检查](experiments/compare_study.py) |
| 结果展示 | [离线演示](demo/)、[图表生成](experiments/plot_study.py)、[页面数据生成](experiments/build_demo.py) |

这项课程研究复用 [FedChain](https://github.com/nju-websoft/FedChain) 的链上登记场景和 [dev 分支](https://github.com/codekkun/Blockchain/tree/551b321c23a36bdf933011f8eb592c114131a496) 的对账及反馈实验。100 个模拟机构对应业务键，网络中实际有两个组织。模型标识和向量是合成数据，未训练模型。所有新实验在单机 WSL2 运行，不能据此推断跨地域生产吞吐量、容灾能力或联邦学习精度。

历史资料保留在[前期实验记录](docs/FedChain实验结果与后续计划.md)、[原有 Docker 操作说明](experiments/README.md)、[Cui 阶段图表](fabric22/adaptive/实验图表.pdf)、[原版报告](fabric22/adaptive/FedChain%20自适应区块容量实验报告（修订版）.docx)及[旧部署指南](https://github.com/codekkun/Blockchain/blob/551b321c23a36bdf933011f8eb592c114131a496/README.md)。不同网络的数值分开解读。封面说明与生成提示词见[插图来源](docs/artwork/README.md)。
