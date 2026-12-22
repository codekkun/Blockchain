# 主实验数据及复核方法

[实验方案](../../plans/reserve-01.md)随采集程序在 [5680e5a](https://github.com/codekkun/Blockchain/tree/5680e5a99587fbefb5a802283d7b885628d4eb33) 提交。完整对照含 18 个新建网络，每批 6 个策略，共 108 轮。每批策略顺序由 `environment.json` 中的 `plan` 给出。采集时的程序、链码和工具摘要保留在同一清单中。后续新增的分析脚本可处理该版本的记录。

**推荐阅读顺序**　先看[课程报告](../../课程研究报告.md)，再用[配置选择表](choices.csv)定位场景和策略，最后通过 `scenario`、`rep`、`policy` 找到同批次的逐轮、逐秒和配置表。逐笔文件用 `batch` 定位，文件内的 `trial` 为 `label` 开头从 1 开始的策略次序。不同网络中的同一个区块号没有可比性。

## 研究图表

[六种策略的入选结果](choices.svg)　·　[同步短峰时间线](timeline.svg)　·　[六次配对差值](paired.svg)　·　[停发条件与尾块](../drain-01/stopping.svg)

## 主要结果表

| 文件 | 可回答的问题 |
|:---|:---|
| [accounting.csv](accounting.csv) | 三场景、六策略各自的总量、损失去向、低负载成功调用分母、最小准入预算及切换次数和延迟是多少？ |
| [choices.csv](choices.csv) | 400 毫秒回执预算下，三种生效期限分别有哪些策略入选？ |
| [budgets.csv](budgets.csv) | 把回执预算改成其他数值时，候选集和入选者从哪个毫秒起改变？ |
| [comparisons.csv](comparisons.csv) | Grace-30 与各基线的六次按时笔数差、每秒均差、中位差及符号翻转结果是什么？ |
| [onset.csv](onset.csv) | 首峰前五秒与后续各峰前五秒的配对结果如何？ |
| [starts.csv](starts.csv) | 高峰刚开始时哪项配置已生效，五秒内各类损失有多少？ |
| [boundary.csv](boundary.csv) | 完整 90 秒、前 89 秒与最后一秒分别完成多少？该表为看到首轮结果后的探索性核对。 |
| [groups.csv](groups.csv)、[pairs.csv](pairs.csv) | 同组描述统计及逐轮 Grace-30 减对照的差值是多少？ |
| [trials.csv](trials.csv) | 每轮汇总结果、负载偏差、资源和积压记录是什么？ |

`valid1000` 是 `good1000TPS` 的分子，统计观测期内实际发出、最终有效且从发送至 Org1 提交日志到达不超过 1,000 毫秒的笔数。平均 TPS 用合计笔数除以观测秒数，正式一轮为 90 秒。`validTPS` 按**提交时刻**落入窗口统计。`issuedValidTPS` 按**发送时刻**落入窗口统计最终有效，不加时限。`caliperTPS` 是工具自身报告值。

含预热的总量按 `n = valid + mvcc + notInBlock` 对账。只看观测窗发出的交易时，按 `sent = valid1000 + late1000 + issuedMVCC + issuedNotInBlock` 对账。`lowP95Ms` 是低负载下成功回执耗时第 ⌈0.95n⌉ 个顺序统计量，这里的 n 只含成功调用。`minBudgetMs` 取六个重复中第五小的有效 P95。若成功观测不足五轮，则不具备入选资格。

`choices.csv` 保留全部六种策略，`eligible` 表示满足回执预算，`selected` 表示在达标者中按时笔数最高，并列者全部保留。`budgets.csv` 的预算区间左闭右开，末档向上延伸。空白表示没有符合条件的策略。`comparisons.csv` 里只有 `waves / V1 / all` 是预设主比较。若一段实际发压偏差超过 5%，还给出去掉该整批配对的 `onTarget` 敏感性分析。小样本下的双侧符号翻转以差值之和的绝对值为统计量，保留零差和并列。

## 对账与重放

| 文件 | 记录单位及使用方式 |
|:---|:---|
| [environment.json](environment.json)、[heights.csv](heights.csv) | 每批环境与日程、各轮起止账本高度和边界哈希。`startHeight` 是本轮第一个可用区块号，`endHeight` 为区块号的排他上界。 |
| [phases.csv](phases.csv)、[segments.csv](segments.csv) | 把本轮所有相同速率时段合并统计，或保留各连续时段。 |
| [high_intervals.csv](high_intervals.csv) | 每个高峰切成五秒片段，`onsetSec` 从高峰起点计算。 |
| [seconds.csv](seconds.csv) | 9,720 个发出秒，`ok500`、`ok1000`、`ok2000` 为期限内有效笔数。 |
| [controller.csv](controller.csv)、[decisions.csv](decisions.csv) | 全部控制采样刻、忙碌和漏采状态，以及触发更新的采样。`rate` 为估计输入速率，`queued` 为在途请求数。 |
| [changes.csv](changes.csv) | 每次切换的决策、命令、配置块观测和命令返回时刻。`lagMs = effectiveMs − decisionMs`。 |
| [cases.json](cases.json) | 每种场景与策略最多选一段机构历史，第三笔为观测期内的版本冲突。样例用于说明过程，不能用样例频数估计冲突率。 |
| [records/](records/) | 18 个 gzip 压缩 CSV，每批含六轮 87,000 笔。逐笔重放并对照多层统计，无需解压到磁盘。 |

逐笔表列名固定，所有业务字段均为整数或空值。`worker` 从 0 到 9，`seq` 从 1 起，机构键为 `org` 加上 `10 × worker + seq % 10`。`sentMs`、`finalMs`、`commitMs` 相对观测开始，负数表示预热期。`success`、`timeout` 和 `endorsementMismatch` 为客户端标记。`height`、`index` 是交易位置，`readBlock`、`readIndex` 是背书读取的版本。`code` 为 0 代表有效，11 代表读版本过期，未进块的六个账本字段留空。

在仓库根目录执行以下命令。第一条检查方案、控制器重放、候选决策和多层统计。第二条逐笔复核发出时间窗、回执延迟、配置块位置、块内上限和写入版本。最后一条同时检查历史差距、主实验与补充实验图表。

~~~bash
python experiments/compare_study.py --check
python experiments/clock_check.py
python experiments/replay_study.py
python experiments/plot_study.py --check
~~~

首读版本来自该键首次已观察到的交易，后续只让有效登记推进版本。公开记录不能恢复完整的通道和签名。原始日志、载荷、管理员身份与连接材料不在仓库内。完整部署、重测和导出步骤见[复现实验](../../../experiments/RESERVE.md)。

## 计时诊断与排除记录

[时钟诊断](clocks.csv)按轮次检查相邻区块。`utcReversals` 是后一个 Peer 日志 UTC 时间早于前一个的次数。`minUtcStepMs` 记录最小 UTC 时间增量，`block` 指向这对区块的后一个，`sameReceiptStepMs` 为同一对区块在日志接收端的单调时钟增量。`minReceiptStepMs` 是本轮最小接收间隔。此表用于诊断，不能用墙钟时间替代原方案的单调时钟。

同步短峰第 2 次重复的首次尝试因人工暂停中断。第一种策略已完成 14,500 笔，第二种策略当时保存了 9,441 条客户端记录。按方案将这一尝试整体排除并在本地保留现场，使用相同种子和次序在新账本上重新执行全部六种策略。这里的 `reserve-01-waves-r2` 只含重新验收通过的一批。同步短峰第 5 次重复的首次尝试也在首轮中断，已记录 1,650 笔客户端请求。同样保留原始现场、整批排除并重新建网。

连续长峰第 6 次重复的首次尝试在第五轮核验失败。该轮客户端记录为 13,798 笔成功和 702 笔失败，共 14,500 笔。Caliper 汇总为 13,745 笔成功和 702 笔失败，共 14,447 笔，另报告了负的最短延迟。错峰短峰第 6 次重复的首次尝试也在第四轮出现相同类型的不一致。客户端成功 14,013 笔、失败 487 笔，Caliper 汇总成功 13,969 笔、失败 487 笔，合计少 44 笔。两个异常轮次各自的相邻区块日志时间一度倒退 1,677 和 1,548 毫秒，同一对记录的单调时钟分别前进 114 和 96 毫秒。尚不能确认汇总差异的根因。已保留第一次尝试的日志与账本，按硬故障处理，整批排除并用相同计划重跑，验收标准未放宽。

通过验收的 108 轮中，54 轮出现相邻区块的日志时间倒退，六种策略各 9 轮。最大倒退为 2,282 毫秒，单调时钟记录的相邻接收间隔最小为 29 毫秒。这里保留所有通过验收的轮次，主指标始终用发送与提交观测的单调时间。下面是事后按时钟表现分组的检查。

| 同步短峰中 Grace-30 和 V1 的日志 | 重复编号 | 各次按时登记笔数差 | 平均每秒差 |
|:---|:---|:---|---:|
| 两轮均无倒退 | 2、3、4 | +320、+758、+761 | +6.81 |
| 两轮均有倒退 | 1、5、6 | +225、+237、+436 | +3.33 |

用 [clocks.csv](clocks.csv) 中的 `batch` 和 `label` 定位 [trials.csv](trials.csv) 的 `valid1000`，同批 Grace-30 减 V1，再以每组总差除以 270 秒。两组差值方向相同，幅度不同。分组并非随机，时钟表现可能与同机运行条件有关，不能据此估算时间倒退的因果影响。重测也可能带来选择偏差。

历史实验、环境试跑、补充停发实验及现场短测均不计入主实验。
