# FedChain 链上登记实验

峰间保留实验的免安装演示、逐笔重放和 Linux / WSL2 原生部署见[新实验复现指南](RESERVE.md)。下文记录原有 Docker 线路及早期实验。

[研究问题和实验顺序](../docs/FedChain实验结果与后续计划.md)中的 P0、P1 和 P2 使用这里的入口。命令在仓库根目录执行。历史分析脚本和 `fcrepro22` 网络无需启动。

## 环境与首次运行

本次实测使用 Windows 11、Python 3.13、Node.js 24、npm 11 和 Docker Desktop 的 Linux 容器。需要 Docker Compose v2、Git，以及可访问 npm、Go 模块代理和 Fabric 镜像的网络。Go 在 `hyperledger/fabric-tools:2.2.15` 内运行。首次部署会下载依赖，准备期间保持 Docker 可用。

本机 TCP 7050、7051、9051 和 19440–19442 需空闲。请为日志和 Docker 数据卷留足磁盘空间。每一批实验串行独占同一个 `fedchain22` 项目，不要同时在其他工作目录运行同名网络。

```powershell
npm --prefix .deps/caliper ci --no-audit --no-fund
python experiments/run.py fixed check-fixed --seed 42
python experiments/run.py switch check-switch --seed 42
python experiments/run.py hot check-hot --seed 42
python experiments/report.py runs/check-switch
```

| 短测 | 输入与时长 | 验收用途 |
|---|---|---|
| fixed | W3，50 TPS，8 秒 | 固定 10 笔、4 秒，核对 400 个请求 |
| switch | W3，100 TPS，18 秒 | 从 10 笔、4 秒起步，第 4 秒调为 50 笔、200 ms，第 11 秒恢复，核查 1,800 个请求和两个配置块 |
| hot | W1，100 TPS，8 秒 | 固定 10 笔、4 秒，核对热点写入产生的冲突 |

短测预热 2 秒。校验重点是请求和账本能逐笔对上，实际的有效率和延迟可能因机器不同而变化。若固定短测没有有效交易，先检查 `caliper.log`、两个组织的锚节点和背书发现。Caliper 进程返回成功不能保证任何一笔写入生效。

## 批量运行和复核

一次 `run.py` 或 `recheck.py` 调用中的完整日程算一批。新批次自动创建证书、部署 Fabric、初始化链码。批内各轮使用同一账本，轮次间只调整实验参数。最后一轮结束后，脚本重新逐笔对账并生成完整报告。全部成功后才删除 `fedchain22` 的容器、网络、三个账本卷及对应的本地部署文件。保留 Go 缓存、源码、逐笔原始记录和报告。后续可直接离线复核。

```powershell
python experiments/run.py p0 p0-local --seed 20261217
# 以下命令可在清理账本后单独执行
python experiments/report.py runs/p0-local
```

- `p0` 共 36 轮、472,500 个请求。每轮先连续预热 15 秒，再观测 60 秒。每个重复内随机安排 100 和 250 TPS，给同一输入下的 6 个条件分配相同种子，再打乱顺序。10 个工作进程按统一起点和各自固定配额发送，不对失败请求重试。计时之外还要等待回执、同步账本、提取区块和对账。
- `screen` 已提供 72 轮固定容量和打包超时初筛的日程。执行前按研究计划核实 W3 的同键重叠情况，确定约束和负载权重。不会自动接着 P0 运行。
- 运行中可查看 `runs/<批次>/summary.csv`。离线复核使用 `python experiments/report.py runs/<批次>`。默认要求所有轮次均有验收记录。加 `--partial` 仅复核已完成轮次，输出单独的 `partial-*.csv`。单轮排查可执行 `python experiments/audit.py runs/<批次>/<轮次>`，会从原始记录重建逐笔表和切换时间线。
- Windows 下运行时会临时请求系统保持唤醒，退出时恢复，不修改电源计划。避免手动休眠。连续两次资源采样相隔超过 10 秒时，该轮会暂停验收，需排查待机或采集异常。
- **中断与续跑**　发压、对账或报告导出失败时保留账本与 `.lab/batch.json`，防止其他批次接管。用相同批次名、种子和计划重跑原命令。若有未完成目录，检查日志和已提交写入后再加 `--retry-incomplete`，原目录归档为 `interrupted-*`。已完成轮次不重复发压。已清理的完整批次再次运行同一命令时只做离线复核，重新发压需换批次名。单独运行 `report.py` 不触发任何清理。
- **手动排查**　需要人为保留网络时在发压命令末尾加 `--keep-ledger`。可用 `python experiments/lab.py status` 查看高度，`python experiments/lab.py stop` 仅停容器，`python experiments/lab.py up` 启动或恢复手动网络。批次外调参可执行 `python experiments/lab.py batch 50 200ms`，再用 `python experiments/lab.py batch 10 4s` 恢复。结束排查或决定放弃失败批次后，用 `python experiments/lab.py clean` 删除本项目部署和账本，原批次随后无法在原链上续跑。新批次不会接管未清理的手动网络。

## P1 与 P2 动态容量实验

新主线使用 W3 和统一的 4 秒打包超时。三种固定策略使用 10、30、50 笔。原反馈和 V1 每约 0.5 秒读取十个工作进程已写出的计数，用各进程最近约 2 秒的增量估计发送速率。只要已有一笔配置尚未在 Org1 确认，就继续采样并暂停发出新指令。原反馈逐级扩容，V1 满足同一扩容条件时直接跳到 50 笔。两者的缩容规则和确认要求相同。

以下命令从仓库根目录运行。新实验请替换两个批次名前缀，保留默认种子 `20261218` 可复现本次输入与运行顺序。若已有原始记录，省略两行 `dynamic.py` 即可离线汇总。下面将复算结果写入批次目录下的独立文件夹，便于与[已发布数据](../docs/results/dynamic-01)比较。

```powershell
$env:FEDCHAIN_RUNS = Join-Path $env:LOCALAPPDATA 'FedChain/runs'
python experiments/dynamic.py p1-online-01 --reps 0
python experiments/dynamic.py p2-online-01 --reps 1 2 3
$batches = @('p1-online-01-r0','p2-online-01-r1','p2-online-01-r2','p2-online-01-r3') | ForEach-Object { Join-Path $env:FEDCHAIN_RUNS $_ }
$outputDir = Join-Path $env:FEDCHAIN_RUNS 'dynamic-01-report'
python experiments/analyze_dynamic.py $outputDir @batches
python experiments/plot_dynamic.py $outputDir
```

- 第 0 批为两轮通路短测。第 1–3 批分别独立部署网络，每批运行两条轨迹各五种策略，均逐笔核对，完成全批报告后自动删除本批账本。中途排查可单独指定重复编号。重跑未完成轮次前检查原始日志和已提交写入，确认后使用 `--retry-incomplete`。若留下未经复核的额外区块，跨轮版本审计会拒绝该批次。
- 每个策略只接收当时可用的采样数据。每轮的 `observations.jsonl` 记录采样行号、实发速率、在途量和决策，`switches.json` 记录配置区块的实际提交时刻。固定组不产生控制决策。复核按相同种子和工作进程配额重建请求，按观测记录重放在线选择。批次完成后在原始目录中单独运行 `report.py` 即可离线重建明细。
- `analyze_dynamic.py` 合并不同批次，核对工作负载摘要及相邻区块哈希，按每个机构键首次观察的读版本初始化离线重放。组间差值均为 V1 减对照。分段表的 `validTPS` 按提交时刻统计，`issuedValidTPS` 按发送时刻统计最终有效交易。限时有效 TPS 以实际发送至链上有效提交为准。客户端超时但最终按时有效仍计入，未进块或版本冲突不计。相邻低负载段在分析时合并，高峰结束后该段最后一笔进块交易的提交滞后单列为 `tailMs`。
- 合并结果中 `probe` 是 P1 短测，`long` 和 `burst` 是 P2 的持续高峰和短时突发。`phases.csv` 按轮合并同档输入，`segments.csv` 保留连续负载区间，`high_intervals.csv` 以每次高峰开始为零点，分 5 秒统计有效写入和节点高度差。`changes.csv` 以预热结束为零点，记录各次决策与实际生效时刻。所有分段均用于诊断，重复单位为整轮。

## W3 与 W4 配对补测

运行前为 243,850 笔交易的日志和账本预留空间。下列批次名用于复跑，不会覆盖已发布的数据。

```powershell
python experiments/run.py w4 w4-local --seed 402501
python experiments/report.py runs/w4-local
python experiments/plot_w4.py runs/w4-local
```

1. `preload-W3` 先通过 `UpdateLocalModel` 写入 100 个原有机构键，`preload-W4` 再写入 18,750 个独立登记键。预写必须全部有效，单独记录在 `preload.csv`。这一步只增加本地模型登记记录，维持实验构建的 100 机构相似度矩阵和原有链码。
2. W3 的每个进程循环使用 10 个键。W4 把进程序号和请求序号编码成登记键。进程 0 使用 `w` 加三位十六进制序号，其他进程在 `w` 后插入一位进程编号。两组的对应键均为 4 或 5 字节。每个 W4 键一轮只用一次，下一轮复用同一组已存在的记录。每个进程最多支持 4,095 笔请求。
3. 正式比较为 250 TPS、4 秒超时，W3/W4 各跑 10、50 笔两档容量。三个重复各包含四种条件，同一重复共用种子，轮换各组出场顺序。预热 15 秒，观测 60 秒。正式轮次共 225,000 笔请求。
4. 完整离线复核会按预写和正式轮次的区块顺序检查读写版本。`heights.csv` 保留每轮边界。`versions.csv` 中的 `staleReads` 是读取版本早于当时最新有效版本的交易数，`matchedSizeChecks` 是与同一重复内已进块的同请求哈希记录核对参数字节数的次数。`commitP95Ms` 选取窗口内实际发送且最终有效的请求，统计从发送到 Org1 写入的延迟，包含客户端超时后才生效的交易。`validAfterStop` 为停发后才生效的业务笔数。
5. `pairs.csv` 同时给出 W4 减 W3 和固定 50 减固定 10 两类差值。每组中，窗口有效 TPS 变化等于窗口全部业务提交 TPS 变化加上窗口无效交易 TPS 的减少量。该分解描述观测结果，不能单独证明某个节点的物理处理上限。

复测某一对条件时可执行 `python experiments/recheck.py runs/w4-local 3 50`。复测会独立建网，按原种子重新预写键，再按第三个重复中容量 50 的种子和顺序连续发压两轮。数据只写入 `recheck-3-50/`，不追加到主结果。复测的区块高度与历史主批次不连续。

本次 `w4-01` 的第 12 轮中断后，先在未继续发压的条件下通过 QSCC 补取了中断区间的区块和 Peer 日志，再按原计划重试。中断轮的已提交写入会影响下一轮读取版本。如需复核含中断的批次，须同时保留该区间的起止高度、客户端记录、区块和时间戳。缺少这些记录时无法完整重放版本。

## W4 饱和区间补测

每批默认重新预写 18,750 个 W4 登记键，保存初始版本，预写不计入正式轮次。每个速率先比较 10 和 50 笔容量各三次，同一重复内配对，更换重复时交换容量顺序。每轮连续发送，预热 15 秒、观测 60 秒，超时为 4 秒。若追加测点时请求数无法均分给 10 个进程，则按秒延长预热至可均分，175 TPS 时预热 16 秒。

```powershell
python experiments/run.py saturation rates-local --seed 150200
python experiments/run.py saturation rates-175-local --rates 175 --counts 10 --reps 5 --seed 175002
python experiments/compare_rates.py docs/results/saturation-local runs/rates-local runs/rates-175-local --reference runs/w4-local
python experiments/plot_rates.py docs/results/saturation-local
```

上例的 `--reference` 只读取先前完成的 `w4-local` 中 6 轮 W4 作为 250 TPS 参照，无需保留原链。若研究问题要求连续使用同一账本，先在上批命令显式加 `--keep-ledger`，再给 `saturation` 命令加 `--previous 上批目录`。脚本核对账本衔接并恢复 `initial-versions.json`，跳过重复预写。最后一批默认仍会清理账本。

默认将日志写入仓库下的 `runs/`。已发布的两批补测通过环境变量 `FEDCHAIN_RUNS` 写到 `$env:LOCALAPPDATA\FedChain\runs`，历史批次仍在 `runs/w4-01`。该变量只改变新批次的根目录，命令中的路径参数需指向实际目录。当时首批以 QSCC 重读的区块 44,249–44,624 核对复测末尾的 18,750 个版本，第二批从首批接续。新流程按独立批次重新部署，区块哈希和预写版本会改变。

`segments.csv` 给出四个 15 秒段的发送量、提交量、积压和高度差。`backlog.csv` 汇总每轮的五个边界，含预热结束时尚未提交的请求。`capacity.csv` 以轮为单位统计，`pairs.csv` 只含同种子、同速率下 50 笔减 10 笔的配对。跨批次汇总前检查工作负载、节流脚本、链码二进制、启动文件与依赖锁文件摘要。

**判断方法**　先检查实际发送速率偏差是否在 5% 内，确认有无冲突及未进块交易。把观测窗口分成四个连续的 15 秒段，按实际发送和 Org1 提交时间计算每段末已发送但未提交的笔数。若窗口提交速率低于发送速率的 95%，未提交量在至少三段增加且最后一段仍在增加，停发时还积压超过一秒的输入量，记为持续积压。若提交速率达到发送速率的 95% 且停发积压不超过一秒的输入量，记为跟上输入。其他情况单列为波动。阈值用于本次诊断，不能直接用作控制器切换阈值。结合 Peer 高度差、延迟、停发后清空时间和重复间差异确定范围。

## 网络和数据边界

- 单节点 Raft、两个组织各一个 Peer、TLS、通道 `mychannel`，三个服务均使用 Fabric 2.2.15。端口只绑定本机。客户端共用本地 Org1 管理员身份。使用 `cryptogen` 生成测试 MSP，使用仓库的外部构建器和 `-tags experiment` 初始化 100 个逻辑机构，默认构建仍为 10 个。四种负载都调用原有的 `UpdateLocalModel`。
- `.lab/` 保存本地密钥、配置、构建产物和部署状态，Docker 卷保存账本。`stop` 只停止本项目容器，再次 `up` 会复用部署。不要分开清除证书和账本。修改链码后要重新构建部署，复用旧卷不会自动升级。
- `runs/` 保存本机的运行结果。这两个目录均被 Git 忽略。不要分享私钥、完整连接配置或未经检查的原始日志。输出目录必须放在 `.lab/` 外。
- 建网前及每轮开始前检查工作区与日志卷的可用空间，短测至少 1 GiB，正式批次至少 2 GiB。检查值只用于防止磁盘耗尽，不能保证整批跑完。Docker 内部可复用的空间与宿主机可用空间分开核对。清除卷后，虚拟磁盘文件可能仍保持原大小。

## 输出与指标

| 文件 | 内容 |
|---|---|
| `manifest.json`、`source/`、`plan.json` | 环境版本、二进制与脚本摘要、运行脚本副本、随机顺序和配对种子 |
| `start.json`、`end.json`、`blocks.jsonl`、`peer.log` | 同步后的高度与哈希、QSCC 提取的交易与配置、Org1 提交时间 |
| `origin`、`client-*.jsonl`、`joined.csv` | 起点和逐笔计划、发送、回执时间，机构、轮次、请求哈希、交易 ID、区块和验证结果 |
| `switches.json` | 决策、发起、配置块在 Org1 提交、命令返回的 Unix 毫秒时间戳 |
| `resources.jsonl`、`samples-*.csv` | 约每 2 秒采集的进程 CPU、驻留内存、账本高度、填块计数和本机卷剩余空间，以及工作进程的收发计数 |
| `trials.csv`、`groups.csv`、`pairs.csv` | 离线复核出的逐轮数据、按条件汇总的统计量，以及同一重复、速率和种子下目标组减基线组的差值 |
| `pool-replay.csv` | 固定 W3 实测的发送、回执和提交时间，回放不同键数。每个进程循环访问总键数的十分之一。统计同键旧请求尚未收到回执的重叠次数，以及计入超时后才提交的交易时的重叠次数。仅估计键复用风险，不能预测扩容后的吞吐量 |

`validTPS` 和 `blockTPS` 的分子按 Org1 在观测窗口内提交的业务交易计算。前者只计有效交易，后者包含无效交易。`p95Ms` 统计窗口内发送且最终收到成功回执的请求，缺失时不能判为达标。组表中的延迟为各轮 P95 的均值。

`valid`、`mvcc`、`other`、`notInBlock`、`unknown` 覆盖包括预热在内的所有请求。只有明确背书或发现失败且账本中缺失时才记为未进块。未知状态会中止验收。超时是独立标记，`timeoutsValid` 是其中最终有效的笔数。`waitMs` 从计划停发到最后回执，`drainMs` 从计划停发到最后业务块提交。

`mvccSameBlock` 表示当前冲突前，同一块已有同键有效写入。余下冲突计入 `mvccCrossBlock`，该归因依赖上传交易只读写一个机构键。`keyOverlaps` 表示发送时还有同键未完成请求的次数。`peakSameKey` 和 `peakQ` 统计客户端未完成量，超时后仍可能有交易在链上等待。`peakLagBlocks` 是采样中排序节点相对较慢 Peer 的最大高度差，各节点读取时间有小幅偏移。`meanFillMs` 是观测窗内首末样本之间累计填充时间增量除以填块次数增量。

## 回归测试

```powershell
python -m unittest discover -s tests
node --test tests/workload.test.js
docker compose -f experiments/compose.yaml exec -T tools sh -ec 'cd /src/chaincode/fedchain/go && go test -mod=readonly ./... && go test -mod=readonly -tags experiment ./...'
```

前两项不需要链上环境。最后一项需要已启动的 tools 容器。
