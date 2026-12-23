# 第 9A 步 CPU 限额粗搜 · search_001

## 宏观结论

**INTERRUPTED，未形成有效测量。** 0.5 核下 300 TPS 独立预热中断，未进入正式 60 秒探测，100、200 TPS 及 0.25 核均未运行。稳定下界、首次过载、候选区间、实测峰值均未知。无候选文件、细搜点或后台任务。不能使用 NOT_FOUND 或 WAITING_FOR_APPROVAL。

![现场记录](figures/interruption.png)

## 原因分析

执行器读取首批交易追踪时因缺少 json 导入而抛出 NameError，守护程序终止本轮 Caliper。预热未满 30 秒，无法形成完整观测窗。按计划 5.1 数据缺失停止。该代码缺陷已修复并通过离线追踪回放，尚未重新实压验证。未发现本次由内存不足引起停止的证据。采样期间主机最少可用 2338.55 MiB，CPU 峰值约 95.3%，短时峰值不足以判断瓶颈。无依据将中断归因于 Fabric。

- 运行前 Docker Desktop 29.8.2，WSL2 docker-desktop 运行，16 逻辑 CPU，Docker 内存 8161755136 字节，主机空闲约 3.94 GiB，CPU 17%，C/E 剩余约 170/349 GiB。仅项目 8 个容器运行。Node 24.18.0、Caliper 0.5.0、fabric-network 2.2.12。历史卷保留，原高度 17055。复用已校验上传和合约源码、原链码包。采用仓库单节点 etcdraft，论文描述为 PBFT。10 worker 原始轮询，容量 10，4 秒，未训练。
- 原 Orderer 无配额，CPU 集合 0–15。Docker 与 cgroup v2 回读均为 CPU 2、50000/100000 微秒。CPU 采样跨度 3.318 秒，含客户端启动，耗用 355432 微秒，平均约 0.107 核。18 个周期中 4 个限流，累计限流 127553 微秒。后续复核仍为 0.5 核。限流发生不能单独证明饱和。
- 新卷初始高度 7，停止后两次核验均为 36，双 Peer 同哈希。285 条客户端发送记录，282 笔按 ID 匹配进块，其中 35 VALID、247 MVCC 冲突。270 条客户端确认均匹配进块，12 笔进块未记录确认，3 条发送未匹配进块。15 条缺终态不等于持续积压，不能计算正式稳态 TPS、延迟和达成率。

## 续跑与证据

来源为 01_coarse/cpu_050/batch_001/warmup/tps300/attempt_01。原 run.json 记录启动时状态，最终状态以中断检查点为准。复查目录 artifacts/debug/post9a。批次 tables/reconciliation.csv 保存逐笔核对，现场图表由 python -B analysis/interrupt9a.py 生成。

仅在重新允许预热后，从项目根执行：

    python -B main.py saturation --capacity 10 --recover-warmup search_001

该入口复核原账本和配置，保留中断批次，在同一搜索下另建 cpu_050/batch_002 及独立卷，从等价初始条件开始。恢复前重新检查 Docker、无关容器及主机资源。禁止自动重试正式点或进入细搜。
