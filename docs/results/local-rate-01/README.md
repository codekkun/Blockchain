# Local-Rate 的审计与复现

首批 20 轮的[采集前计划](../../plans/local-rate-01.md)和[实验结果与后续计划](../../FedChain实验结果与后续计划.md)。压力代码为 `7a13bb9`，基于 `47f3c04`。本地策略仅适用于该实验的 `mychannel`。源码见[事件循环补丁](../../../experiments/localrate/chain.patch)、[切块逻辑](../../../experiments/localrate/cutter.go)和[批次入口](../../../experiments/local_rate.py)。

## 查看与核验结果

在仓库根目录运行以下命令，无需启动网络。使用 Python 3.10 或更新版本。

```powershell
python experiments/local_results.py
python -m unittest discover -s tests -p test_local_rate.py
```

- [scores.csv](scores.csv) 每轮一行，平峰与高峰按计划序号划分，`ok` 是两者在 1 秒内有效提交的合计。对齐组没有高峰。P95 只统计成功回执，低负载成功分母另列。线上的通道配置交易与内存中的档位变化分开计数。两项切换计数的统计范围包含预热和续发。
- [segments.csv](segments.csv) 按相邻同速率段合并，排除预热和续发。`meanConfirmMs` 统计段内计划发出且最终收到链上结果的非超时请求，包含版本冲突。`blockTPS`、`meanBlock` 按 Org1 在段内提交的业务块计算，包含无效交易。以 `cut` 开头的列按排序节点切出时间统计，仅对 Idle 和 Rate 可用。`outside` 表示实际发送时间越出该计划段的笔数。发出和入队的间隔各自在段内的实际时间序列中计算，`Gap15` 为相邻间隔至少 15 ms 的次数，单位为次。
- [peaks.csv](peaks.csv) 按高峰列出前 1、5 秒及时登记数及损失分解。每个高峰前 1 秒和前 5 秒的分母分别为 250 与 1,250 笔。`detectMs` 是峰内首次升档时刻，若此前已在高档需要结合[状态记录](transitions.csv)解释。`cut50Ms` 要求 50 笔均在该峰开始后入队且在峰内切出。`commit50Ms` 为峰内第一个满 50 笔块的提交偏移。`config50Ms` 为外部控制器扩容配置在 Org1 提交的偏移。
- [trials.csv](trials.csv) 为标准审计结果，`n`、最终状态、资源和块数量包括预热及续发，`validTPS` 等窗口指标沿用通用脚本从预热结束到停发的统计。升峰主对照使用 [scores.csv](scores.csv) 的预设 4,240 笔，切勿用整轮统计替代。另有[区块边界](heights.csv)、[在线配置变更](changes.csv)和[环境清单](environment.json)。
- [cuts.csv](cuts.csv) 记录本地切块。max 为通道笔数上限，local10 为低档主动切块，idle 为空闲，timeout 为通道打包超时，bytes 为原生字节限制。统计时区分切出与提交，不能用区块大小反推出原因。[窗口敏感性](sensitivity.csv)固定各轮真实入队序列，改变窗口或升降阈值。稳定升档定义为进入高档后在该峰中连续维持至少 1 秒。最慢稳定时间取各峰最大值，空值表示至少一个峰未达，0 可能是峰前已在高档。替代参数均是事后探索。
- [逐笔数据](transactions.csv.gz) 沿用 [W3 压缩格式](../../../experiments/replay_study.py)，时间相对预热结束。[入队及切块跟踪](arrivals.jsonl.gz) 的纳秒数相对发压开始，含预热。入队时间在原生 Ordered 返回后记录，使用排序节点单调时钟及其启动时的墙钟锚点。切块为本地 Cut / Ordered 执行后记录的墙钟，Org1 使用 Peer 提交日志，客户端使用宿主机时间。跨时钟差值仅作近似诊断，不用两种时钟的差值验证 15 ms 定时器精度。公开记录移除了完整交易 ID、私钥和连接配置，支持复算，无法代替原始区块的独立取证。

## 从头采集

按[原有 Compose 环境说明](../../../experiments/README.md)准备镜像和 Caliper 依赖。主机需要 Python、Node、Git、curl 和 Docker Compose。构建脚本固定 Fabric 2.2.15 源码归档及 SHA-256，在禁网的 tools 容器中用 Go 1.21.6 和 vendored 依赖测试、编译。定制程序仅通过[单独的 Compose 配置](../../../experiments/compose.adaptive.yaml)挂载，官方对照走原镜像。未修改系统全局 Orderer。

```powershell
python experiments/localrate/build.py
python experiments/local_rate.py plan
python experiments/local_rate.py run local-check
python experiments/local_results.py --export runs --label local-check --dest runs/local-check-report
python experiments/local_results.py --dest runs/local-check-report
```

每轮独立部署，串行独占 `fedchain22`。正式采集要求源码工作区干净。可用 `--first 5 --last 10` 选择连续轮次。已验收轮次可离线重查。失败时先保留原始批次，诊断并归档后再独立重测，不能把残留账本当作新链。若设置过 `FEDCHAIN_RUNS`，导出时将 `--export runs` 改为实际原始目录。合并报告需要全部 20 轮。图表可用 `python experiments/plot_local_rate.py` 从仓库内发布的 CSV 重新生成。
