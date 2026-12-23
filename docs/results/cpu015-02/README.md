# cpu015-02　限核 W1 四组配对数据

[结论与改进计划](../../FedChain实验结果与后续计划.md)见第 10 节。[预先冻结的设计](../../plans/cpu015-02.md)包含参数、轮次顺序和判定逻辑。所有正式批次均使用 `5bd18d0`，2026-12-23 至 24 在同一台 Windows 主机上串行完成。实验没有修改 KUN 分支。

## 复核入口

在项目根目录使用 Python 3.10+，无需运行 Docker。第一条命令核对全部公开数据，第二条核对策略自身的六项测试。

```powershell
python -B experiments/cpu015_v31_results.py
python -B -m unittest algorithms.strategy_1.v001.test_policy -v
```

有原始目录时可独立重建所有结果。重建时重新读取 Caliper 回执、背书和超时日志、两个 Peer 的高度边界、Org1 提交日志、区块读写集、Orderer 决策向量和 CPU 采样。所有批次的临时账本已清理。

```powershell
python -B experiments/cpu015_v31_results.py --export --raw runs --dest runs/cpu015-02-recheck
```

外部策略[设计和入口](../../../algorithms/strategy_1/README.md)使用临时成员编号。把该目录复制到独立的 KUN `a12c47f` 验收环境，执行 `python -B main.py test strategy_1.v001`。本次保留原版测试文件，8 项公共测试和 6 项个人测试均通过。策略只作建议，通道配置由本分支实验平台执行。

## 数据索引

| 文件 | 如何使用 |
|---|---|
| [逐轮指标](scores.csv) | 96 行，每行一次正式测量。按 batch 和 scenario 定位 |
| [三次汇总](groups.csv) | 各指标独立取中位数。带 sum 后缀的字段为三次合计，min 和 max 为范围。incomplete 统计含未进块请求的轮数 |
| [配对差](pairs.csv) | 同场景、同种子下 V3.1 减对照。total_pct 为百分比，delay_ms 为毫秒，valid_gain 为有效 TPS 差，valid_1s_gain 为笔数差。diagnostic 标明至少一侧无效或未全量进块 |
| [10 秒分窗](windows.csv) | 每轮六个窗口。sent、committed、confirmed 为各窗实际事件计数，pending 为窗末未终态请求数 |
| [动态分段](phases.csv)和[分段汇总](dynamic.csv) | 每次升降轨迹分低载、高峰、回落三段。按同序号的 10 个 worker 组成计划请求组，逐段算确认和有效性。commit_tps 按该时间段的实际进块算，earlier 是其中由先前阶段发出的笔数 |
| [本地切块](controller.csv) | 每次的档位变化时间、恢复保护、切块原因、尾块等待和实际 Raft 停接时间。switches_ms 为相对计划起点的毫秒和切换后目标 |
| [配置生效](config.csv) | 每笔配置交易的建议和生效时刻。apply_ms 计至 Org1 提交，readback_ms 计至平台完成回读 |
| [实时观测复核](observer.csv) | ticks 记录全部观察，busy 时暂停下发。skipped 为监测缺失数，late 是事后重建与在线窗口不一致的次数 |
| [排除的预热和试跑](excluded.csv) | 12 个正式批次的预热、00 和 13 两批的 5 个联调点。controller、observer、config 中的 rep=0 或 preheat 行同样不参与正式统计 |
| [静态图](sweep.svg)和[动态图](dynamic.svg) | 图表随离线复核重建并逐字比对。静态确认延迟用对数坐标，动态延迟分段独立缩放 |

## 统计口径与完整性

- `total` 从首发到最后一次业务进块，分子包括有效和无效交易。`valid` 只计有效交易。未进块及配置交易均不算业务吞吐。`steady` 只用于静态正式点，按首发后第 10 至 60 秒内的业务进块数除以 50。`drain_s` 为发压窗口截止到最后一笔提交的非负差，`last_commit_gap_ms` 从最后一次实际发送计时。
- `all_delay` 为全程得到明确回执的样本平均确认秒数，包括 MVCC 冲突。p50_ms、p95_ms 使用相同样本。`delay` 用于稳态增长判断。`valid_1s` 是 1 秒内确认且有效的笔数。超时不当作零延迟，是否进块另查账本。coverage 以所有发送请求为分母。
- 严格筛选只用于 84 个静态点。35 个 TRACKING、7 个 OVERLOAD_CANDIDATE、3 个 UNCERTAIN、39 个 INVALID。后者均有未进块请求。12 个动态点独立标记 DYNAMIC，全部有背书不一致。中位数保留全部已完成轮，不能用来替代正式饱和判定。
- 966,000 笔正式请求中 957,323 笔进块，58,940 笔有效，898,383 笔 MVCC 冲突，8,677 笔背书不一致未进块。另按回执统计，有 950,826 笔明确确认，6,497 笔超时。这些超时全部已进块，其中 6 笔有效，不能与进块数再相加。未出现未知终态。共 44,492 个业务块，另有 23 个正式策略配置块。
- 交易时间按计划起点相对毫秒，切块时钟为相对纳秒。正式各组使用调用适配器前的客户端时刻，V3.1 联调批 00 延续旧版 Caliper 计时。10 秒窗从首笔实际发送开始，动态阶段按计划时间切分。CPU 限流比例为被限流周期数除以计量周期数，不等于进程停顿时间。
- 00 为 V3.1 技术试跑，01–12 为正式批次，13 为外部联调。每个 `batch-NN.json` 保存软件、二进制和输入摘要、顺序、配置及链高边界，对应 `batch-NN.jsonl.gz` 每行一轮。tx 列序见 JSON 的 columns，包含原始读版本、位置、发送、确认、进块和验证信息。cpu、cuts、events、decisions 保留采样、切块、配置及在线观测。客户端交易标识、证书与完整日志未写入压缩包。
- 公开数据可复算读版本、跨块冲突、本地目标、切换、观测输入对应的策略输出和所有表格。核实真实交易 ID、实时事件流或背书失败原文需本地原始日志。所有正式点均按原计划完成，无中断替换。
