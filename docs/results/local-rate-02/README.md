# Local-Rate V2 配对实验

[实验结果与后续计划，第 7 节](../../FedChain实验结果与后续计划.md) · [采集前锁定的计划](../../plans/local-rate-02.md) · [上一批](../local-rate-01/README.md)

**V2 减少了 100 TPS 的抖动，仍未改善全程限时有效登记数。** 反复短峰中，V2 低载 P95 中位数为 111 ms，V1 为 300 ms。每个主策略计分 203,650 笔，固定 50 / 200 ms 按时 203,621 笔，Rate-V1 按时 203,509 笔，Rate-V2 按时 199,665 笔。建议先检查第 114、115 轮的高峰损失再解读延迟。第五次重复的慢轮完整保留。

## 从仓库离线复核

使用 Python 3.10 或更新版本，在仓库根目录运行。复核与绘图无需启动 Docker，也不需要原账本。首批的入队数据用于复算离线候选。

```powershell
python experiments/v2_results.py
python experiments/plot_local_v2.py
python -m unittest discover -s tests -p "*v2*.py"
```

期望输出为 `Verified 117 trials, 1169100 requests, 176 phase pairs`。复查内容包括请求配额、交易顺序、跨轮读写版本、提交结果、每块容量与范围、控制器升降档、目标、定时器和分组统计。176 个分段配对由 6 对构建对齐、160 对主对照、10 对稀疏计时比较构成，同一轮参与多个比较。

- [groups.csv](groups.csv) 按场景、阶段速率和策略分组。请求和结果列为计数合计，`okPct` 为合并比例，`minOKPct` 为最差轮，`pass995` 为达到 99.5% 的轮数。延迟、速率、区块和资源指标为各轮中位数。
- [comparisons.csv](comparisons.csv) 和 [pairs.csv](pairs.csv) 分别给出逐对差的汇总和每个种子的原始差。方向为 `policy − reference`，延迟负数表示更快，按时率差单位为百分点。`faster` 只数 P95 严格下降的配对。[短峰图](burst.svg)里各列的点从上到下是第 1–5 次重复。
- [scores.csv](scores.csv) 按一轮内相同速率合并。P95 只统计成功回执。`meanConfirmMs` 为已进入区块且未超时请求的平均回执耗时，含版本冲突。`ok` 要求从实际发送到 Org1 有效提交不超过 1 秒。每行满足 `sent = ok + mvcc + missing + late`。窗口内实际发送、业务提交、有效提交的计数分别除以窗口长度得到 `sentTPS`、`blockTPS`、`validTPS`，跨界提交会使它们和计划样本数折算的速率不同。
- [segments.csv](segments.csv) 合并相邻同速阶段，按每个工作进程的计划序号划分请求，排除预热与续发。77 笔实际发送越过段边界，仍按计划计分。`firstCorrectMs` 记录从阶段开始到首次进入所需档位的时间，已处于该档记 0。`reversals` 为切入相反档位的次数。[peaks.csv](peaks.csv) 只统计每次 250 TPS 阶段的前 5 秒，每行 1,250 笔，回落组已在 250 TPS 预热。
- [transitions.csv](transitions.csv) 给出所有本地切换和相对预热结束的时刻，含预热与续发。[回落图](fall.svg)只画降速后的 15 秒。`highTimePct` 按时间积分。`inflight2` 数在途块数至少为 2 的入队事件，`highInflight2` 还要求处于高档。Rate-V1 只记录此信号。[pressure.csv](pressure.csv) 仅列 Rate-V2、Sparse-3 中触发过高档背压规则的块，每块一行，`hits` 为触发入队数，`lastTarget` 为最后一次入队的目标，`size` 为实际块大小。
- [costs.csv](costs.csv) 统计含预热和续发的完整业务区块和字节数。分段表中的 `blocksPerK`、`bytesPerK` 将一个块及其字节数在块中各交易间均摊，按每千笔计划请求折算，未进块请求贡献为零。字节数来自 Org1 返回的完整序列化区块。单笔块占比按窗口内提交块计算。CPU 取每个连续窗口内两端的进程 CPU 秒差，按有效采样时长合并。Peer 落后为排序节点与两 Peer 较低高度的正差，采样峰值不等于持续积压。
- [trials.csv](trials.csv)、[heights.csv](heights.csv) 与 [environment.json](environment.json) 保存整轮审计、账本边界、软件版本、镜像和构建标识。共 36 次独立建网、61,709 个业务块、28,596 次本地切块，轮内无配置变更。整轮请求总量含预热和续发，常规窗口指标从预热结束统计到停发。正文使用分段表。
- [transactions.csv.gz](transactions.csv.gz) 遵循 [W3 逐笔格式](../../../experiments/replay_study.py)，毫秒以预热结束为零。[telemetry.jsonl.gz](telemetry.jsonl.gz) 每轮一行，包含按高度记录的块字节、CPU 采样（相对预热结束的毫秒和三个进程的累计 CPU 秒）、同步采样的高度差和原始切块序列。切块及入队纳秒以开始预热为零，按排序节点单调时钟记录，跨机器时钟偏移只用于近似定位。公开数据移除了交易 ID、证书、私钥和连接配置。复算不能代替对原始签名区块的独立取证。
- [offline.csv](offline.csv) 固定首批 3 条 Rate 入队轨迹，压力按 0 重放 5 组参数，仅用于筛选规则。离线不模拟排队、背书及提交反馈。

## 重新采集

实测基于 `524f72f`，同一份自编译 Fabric 2.2.15 二进制用于 Off、Rate-V1、Rate-V2、Sparse-3，官方对照使用原镜像。按 [Compose 实验说明](../../../experiments/README.md)准备环境。保持源码工作区干净，使用一个全新的原始数据根目录，避免与已有批次混合。以下命令在独立 PowerShell 窗口中执行，首次重跑使用 `runs/repeat-v2`。

```powershell
python experiments/localrate/build.py
python experiments/local_v2.py plan
$env:FEDCHAIN_RUNS = Join-Path $PWD "runs/repeat-v2"
python experiments/local_v2.py run local-rate-02
python experiments/v2_results.py --export "$env:FEDCHAIN_RUNS" --dest runs/repeat-v2-report
python experiments/v2_results.py --dest runs/repeat-v2-report
```

`--first` 和 `--last` 选择批次编号 1–36。全量发布需要 36 批。审计成功后仅清理本批临时部署和账本，原始日志保存在指定目录。失败批须独立归档，不能混入正式配对。导出会重跑原始对账和版本核验，默认离线复查只读仓库证据。

[控制器](../../../experiments/localrate/cutter.go)在通道初始化时读取 [Compose 环境变量](../../../experiments/compose.adaptive.yaml)。`ADAPTIVE_WINDOW_MS`、`ADAPTIVE_UP_TPS`、`ADAPTIVE_DOWN_TPS`、`ADAPTIVE_TARGET_FILL_MS`、`ADAPTIVE_IDLE_MS`、`ADAPTIVE_SPARSE_IDLE_MS`、`ADAPTIVE_DOWN_WINDOWS` 分别控制窗口、升档、降档、目标填块时间、普通空闲时间、稀疏空闲时间和降档窗口数。改动参数需重新部署，无需重新编译。正式 [配对运行器](../../../experiments/local_v2.py)逐批固定变量并读取实际启动日志核对参数，避免继承外部环境造成混组。
