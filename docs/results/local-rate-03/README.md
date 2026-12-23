# Local-Rate V2.1 实链配对与恢复诊断

[实验报告第 8 节](../../FedChain实验结果与后续计划.md) · [预先锁定的实验计划](../../plans/local-rate-03.md) · [V2 原始批次](../local-rate-02/README.md)

## 如何读这批结果

**正式四组按时笔数**　Rate-V2-50 为 203,426，固定 50 / 200 ms 为 202,915，固定 30 / 4 s 为 202,672，Rate-V2-30 为 195,165。各组分母均为 203,650。相对固定 50 的总差为 +511 笔，逐次差为 0、+409、−1、−112、+215，暂不能断言稳定提高。

前 4 批共 7 轮标为 `diagnostic`，复用 V2 第五次的输入种子，检查旧慢轮能否复现。第 5–24 批共 80 轮标为 `paired`，每个策略独立建网 5 次，每次运行同样的 4 条轨迹。只有后 80 轮参与排名。轮次编号在整个数据集中唯一，区块高度只在本批内唯一。每次重复内四种策略的输入种子相同，前四次轮换策略和轨迹顺序，第五次反序。观察单位是完整重复，四条轨迹共用同一条链，不能作为四个独立样本。

| 要回答的问题 | 数据表及口径 |
|---|---|
| 谁按时完成的登记最多？ | [totals.csv](totals.csv) 逐次列出 40,730 笔计分请求，`rep=all` 合计每组 203,650 笔。高峰为每次 26,750、合计 133,750 笔。[损失图](losses.svg)保留各次结果。 |
| 平峰与高峰分别如何？ | [groups.csv](groups.csv) 按轨迹、速率、策略分组。延迟、块数和资源指标取 5 个逐轮统计量的中位数，结果计数合计。`pass999`、`pass995` 为达到相应按时率门槛的轮数，`minOKPct` 为最差轮。 |
| 同次输入下的改变量是多少？ | [pairs.csv](pairs.csv) 和 [comparisons.csv](comparisons.csv) 采用候选减参照。P95 差为负表示更快，按时率差为百分点。两候选各对两固定策略，另有 30 对 50 候选，共 5 种比较 × 4 条轨迹 × 2 个速率 × 5 次重复。 |
| 哪个阶段出了问题？ | [scores.csv](scores.csv) 逐轮合并同速率阶段，[segments.csv](segments.csv) 保留各段，[peaks.csv](peaks.csv) 只取每个 250 TPS 峰前 5 秒，每段 1,250 笔。回落场景在 250 TPS 已预热。 |
| 保护何时介入？ | [guards.csv](guards.csv) 记录长间断保护 `restart` 与快波升档 `wave`。[transitions.csv](transitions.csv) 只记实际切换，保护触发不一定发生切换。[locks.csv](locks.csv) 逐块列出 30 笔候选首次锁定到 50 的笔序、实际大小、切出原因及首笔至切出时间。仅诊断组旧控制器使用[旧版逐笔背压表](pressure.csv)。 |
| 哪些间断确实存在流控？ | [recovery.csv](recovery.csv) 汇总自适应组。入队间隔为两次相邻入队的差值，暂停时长为排序节点因达到在途块上限关闭接收至恢复接收的时长，关联到下一次入队。两者应分别解读。[gaps.csv](gaps.csv) 保留高峰中结束的至少 400 ms 的间断，`interior` 要求起点和终点同处这一高峰。 |
| 如何重放旧故障？ | [historical.csv](historical.csv) 从 V2 第 109、114、115 轮筛选间隔至少 400 ms 后连续三个 `local10` 块。已无窗口历史，按记录的上一档位、切块时刻、入队时间和在途数重放，未知流控时间取 0，止于首次不同的切块决策。旧记录不足以预测重排后积压或按时率。20 TPS 同步流量自然每 500 ms 一波，因此不能把低速段的连续小块直接视为故障。 |
| 降速后为什么仍有积压？ | [fall.csv](fall.csv) 与 [lag.csv](lag.csv) 记录计划降速前后排序节点和较慢 Peer 的非负高度差。窗口为降速后 0–15 秒，15–17 秒仍续发，`lagAfter` 包含续发及停发后的采样。[回落图](lag.svg) 展示 30 笔候选五次轨迹。 |
| 同步波是否跨块？ | [waves.csv](waves.csv) 为补充诊断。每个同步高峰按十个进程的相同计划序号定义一波。仅 10 笔都入块的波计入 `complete`，其中跨多个区块的波计入 `split`。提交延迟限有效交易，回执延迟限成功请求。该指标没有单独控制队列和配置，不能用来确定最优块大小。 |

按计划序号选取请求，排除预热及续发。回执 P95 只看成功回执，取升序中第 ⌈0.95n⌉ 个。按时要求从实际发送到 Org1 有效提交不超过 1 秒，分母含未成功的请求。每段均满足 `sent = ok + mvcc + missing + late`。提交窗口内的实际 TPS、CPU、每千笔块数及区块字节的口径与 [V2](../local-rate-02/README.md)一致。区块字节为序列化业务块长度，按同块交易笔数均分，未入块请求分摊为零，不含状态库或索引。全程每千笔指标按各段计分请求数加权。

## 复核与采集

在仓库根目录使用 Python 3.10 或以上版本。默认命令读取脱敏证据和上一批旧日志，无需启动 Docker。核验包括每笔配额与提交状态、账本高度、读写版本、打包目标和时钟、每组配对及导出表的精确内容。

```powershell
python experiments/v21_results.py
python experiments/plot_local_v21.py
python -m unittest discover -s tests -p "*v21*.py"
```

[逐笔数据](transactions.csv.gz) 沿用 [W3 格式](../../../experiments/replay_study.py)，毫秒相对于预热结束。[遥测](telemetry.jsonl.gz) 每轮一行，包括块字节、CPU、Peer 高度差与切块。入队和切块时间为相对发压起点的纳秒，`stalls` 也是纳秒，来自单调时钟。各组件时钟间的偏移仅供近似诊断。[trials.csv](trials.csv)、[heights.csv](heights.csv)、[costs.csv](costs.csv) 和 [environment.json](environment.json) 保留整轮审计、边界及环境。整轮请求量、块量含预热和续发。压缩数据不含完整交易 ID、证书及连接信息，不能用于验签。

需要重新采集时按 [Compose 环境说明](../../../experiments/README.md) 准备依赖，使用干净的源码工作区和新的原始目录。各批串行独占实验网络，原始审计通过后自动清理本批账本。正式实测使用 `eb3ff43`，复核脚本在此后加入。默认发布和复核需要 24 批，采集时可用 `--first` 和 `--last` 选择范围。

```powershell
python experiments/localrate/build.py
python experiments/local_v21.py plan
$env:FEDCHAIN_RUNS = Join-Path $PWD "runs/repeat-v21"
python experiments/local_v21.py run
python experiments/v21_results.py --export "$env:FEDCHAIN_RUNS" --dest runs/repeat-v21-report
python experiments/v21_results.py --dest runs/repeat-v21-report
```

## 中断与样本取舍

第 8 批在应用更新时中断，第 19 批发生长时间采样中断、Caliper 与部署命令超时，第 21 批按用户要求暂停。三批均保留原始文件，使用同一计划、种子和构建重建整批。第 8、19 批中断前各有一轮已形成完整结果，第 21 批没有完整轮。三次未完成的批次均未拼入配对。没有按成绩剔除已验收批次。

为核查重跑是否改变方向，第 8 批中断前首轮（同步，Rate-V2-30）按时 4,240 / 4,240，正式重跑为 4,177 / 4,240。第 19 批中断前首轮（回落，Rate-V2-50）按时 5,116 / 5,250，正式重跑为 5,250 / 5,250。若仅作敏感性检查，以这两条旧记录分别替代正式轮次，两组总数将变为 195,228 和 203,292，排序不变。正式结果始终使用完整批次。

合并目录复核输出为 `Verified 87 trials, 1001580 requests, 200 phase pairs`。另从本机原始 `joined.csv` 按计划时间独立重算，按时、冲突、逾期、未进块和成功回执 P95 逐项一致。54 笔实际发出时间越过所属阶段边界，仍按原计划计分。
