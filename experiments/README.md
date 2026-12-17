# FedChain 链上登记实验

[研究问题和实验顺序](../docs/FedChain实验结果与后续计划.md)中的 P0 使用这里的入口。命令在仓库根目录执行。历史分析脚本和 `fcrepro22` 网络无需启动。

## 环境与首次运行

本次实测使用 Windows 11、Python 3.13、Node.js 24、npm 11 和 Docker Desktop 的 Linux 容器。需要 Docker Compose v2、Git，以及可访问 npm、Go 模块代理和 Fabric 镜像的网络。Go 在 `hyperledger/fabric-tools:2.2.15` 内运行。首次部署会下载依赖，准备期间保持 Docker 可用。

本机 TCP 7050、7051、9051 和 19440–19442 需空闲。请为日志和 Docker 数据卷留足磁盘空间。每一批实验串行独占同一个 `fedchain22` 项目，不要同时在其他工作目录运行同名网络。

```powershell
npm --prefix .deps/caliper ci --no-audit --no-fund
python experiments/lab.py up
python experiments/lab.py status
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

```powershell
python experiments/run.py p0 p0-local --seed 20261217
python experiments/report.py runs/p0-local
python experiments/lab.py stop
```

- `p0` 共 36 轮、472,500 个请求。每轮先连续预热 15 秒，再观测 60 秒。每个重复内随机安排 100 和 250 TPS，给同一输入下的 6 个条件分配相同种子，再打乱顺序。10 个工作进程按统一起点和各自固定配额发送，不对失败请求重试。计时之外还要等待回执、同步账本、提取区块和对账。
- `screen` 已提供 72 轮固定容量和打包超时初筛的日程。执行前按研究计划核实 W3 的同键重叠情况，确定约束和负载权重。不会自动接着 P0 运行。
- 运行中可查看 `runs/<批次>/summary.csv`。离线复核使用 `python experiments/report.py runs/<批次>`。默认要求所有轮次均有验收记录。加 `--partial` 仅复核已完成轮次，输出单独的 `partial-*.csv`。单轮排查可执行 `python experiments/audit.py runs/<批次>/<轮次>`，会从原始记录重建逐笔表和切换时间线。
- Windows 下运行时会临时请求系统保持唤醒，退出时恢复，不修改电源计划。避免手动休眠。连续两次资源采样相隔超过 10 秒时，该轮会暂停验收，需排查待机或采集异常。
- 复用同名批次、相同种子和相同计划时，程序重新核验成功轮次。若有未完成目录，检查日志并确认原进程已停止后，在原命令末尾加 `--retry-incomplete`。原目录保存在批次内的 `interrupted-*`，使用原计划重新执行该轮。变更发压逻辑、依赖锁、部署二进制或日程时使用新批次名。
- 需要手动测试链上配置时，在批次外执行 `python experiments/lab.py batch 50 200ms`，再用 `python experiments/lab.py batch 10 4s` 恢复。批次正常结束或捕获到异常时会尝试恢复 10 笔、4 秒。若进程被强制终止，下一轮会先同步高度并重新设定和读回参数。

## W3 与 W4 配对补测

在已启动的同一网络上执行。运行前为 243,850 笔交易的日志和账本预留空间。下列批次名用于复跑，不会覆盖已发布的数据。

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

若需要检验重启或机器负载波动对某一对条件的影响，可在原批次完成后执行 `python experiments/recheck.py runs/w4-local 3 50`。这会沿用第三个重复中容量 50 的种子、顺序和已预写的键，连续复测两轮。数据只写入 `recheck-3-50/`，不追加到主结果。

本次 `w4-01` 的第 12 轮中断后，先在未继续发压的条件下通过 QSCC 补取了中断区间的区块和 Peer 日志，再按原计划重试。中断轮的已提交写入会影响下一轮读取版本。如需复核含中断的批次，须同时保留该区间的起止高度、客户端记录、区块和时间戳。缺少这些记录时无法完整重放版本。

## 网络和数据边界

- 单节点 Raft、两个组织各一个 Peer、TLS、通道 `mychannel`，三个服务均使用 Fabric 2.2.15。端口只绑定本机。客户端共用本地 Org1 管理员身份。使用 `cryptogen` 生成测试 MSP，使用仓库的外部构建器和 `-tags experiment` 初始化 100 个逻辑机构，默认构建仍为 10 个。四种负载都调用原有的 `UpdateLocalModel`。
- `.lab/` 保存本地密钥、配置、构建产物和部署状态，Docker 卷保存账本。`stop` 只停止本项目容器，再次 `up` 会复用部署。不要分开清除证书和账本。修改链码后要重新构建部署，复用旧卷不会自动升级。
- `runs/` 保存本机的运行结果。这两个目录均被 Git 忽略。不要分享私钥、完整连接配置或未经检查的原始日志。批次之间沿用账本，不清空世界状态。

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
