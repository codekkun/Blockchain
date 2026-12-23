# 在 Linux 或 WSL2 上复现 2 号策略

这是个人分支的实链对照，结果与组长的实验编号分开。[实验计划](plan.md)记录轮次顺序、统计口径和选版条件。组长的 `main.py saturation` 仍只测固定容量，不需改动该入口。

## 先核查已发布结果

在仓库根目录用 Python 3.10 或更新版本运行。离线复核只需标准库。

```sh
python -B -m unittest algorithms.strategy_2.lab.test_metrics
python -B -m algorithms.strategy_2.lab.verify
python -B -m algorithms.strategy_2.lab.chart
```

每轮保存两份资料。

- `rows.csv.gz` 每行对应一次业务请求，时间为相对最早发压进程起点的毫秒数。`sent_ms` 为发送，`end_ms` 为客户端返回，`commit_ms` 为 Org1 提交日志到达观测进程的时刻。`block`、`code`、`status` 分别为块号、链上校验码和 SDK 状态。未进块的请求不能进入总吞吐量。客户端超时后实际进块的请求仍会计入。
- `trial.json` 记录参数、原始数据校验值、观测、决策、配置块、相对生效时间和 CPU 采样。`quota` 的计数差覆盖 Caliper 启停，`scores.csv` 的平均用核数取最靠近发压起点与末笔进块的两个样本计算。0.15 是上限，实际消耗可低于此值。

表中 `blocks` 是含首次进块业务交易的区块数，`slot_blocks` 还包含只有重复交易的业务块。用 `retry_ms` 记录含重复广播的块时间，`retries` 按块号记录重复笔数。主指标 `total` 以最后一笔首次进块计时；辅助列 `through_last_slot_tps` 分子相同，分母延长到最后一个含本轮广播的业务块（`last_slot_ms`）。两列都排除配置块。确认覆盖率 `coverage` 的分母为实际发出的全部请求，含边界后的尾部发送。

第一条是单元测试，第二条复算 `scores.csv`，第三条重绘 `comparison.svg`。核验会重放每次策略调用并检查实际配置变化、前后高度差和 CPU 采样。在线采集时已逐项比对交易 ID、参数、校验码和区块顺序。离线文件去掉了身份、业务参数、绝对时间与交易 ID，不能替代原始账本的独立审计。

现场从 Peer 日志读取窗口内的物理交易笔数。若 SDK 重试导致同 ID 重复进块，则这些槽位不能再次计入总吞吐。核验器用首次进块记录重算每个决策窗口的吞吐，任何不符都会拒绝该轮。确认延迟与未终态数用调用当时可读的 SDK 事件，异步写入落在窗口边缘可能使个别记录与事后重算相差一条。

## 实验环境

- 普通 Linux 用户，x86-64、cgroup v2、systemd，逻辑 CPU 2 可用。仅给排序节点单独建组，核验 `cpu.max=15000 100000` 和 `cpuset.cpus.effective=2`。不限制两个 Peer、链码和 Caliper。仅向 Linux 回环地址提供实验服务。
- 原生进程运行真实 Fabric 2.2.15，单排序节点 Raft、两个组织各一个 Peer。脚本复用[已发布的原生建网和区块审计代码](https://github.com/codekkun/Blockchain/tree/1ff99cdf2fce9919227fb8f7cf108ff6e49475e1/experiments)。使用该版本的实验链码初始化 100 个机构键，原轮询实际只操作 10 个。每次发送都调用 UpdateLocalModel。没有训练神经网络。
- Caliper 0.5.0、fabric-network 2.2.12 采用 KUN 的依赖锁。校验上游 upload.js 内容，10 个进程均按 org1 到 org9 再到 org0 循环，100 维随机向量，fixed-rate 和 txDuration。不同轮次有相同的调度参数，但随机载荷及实际到达时间并非逐笔相同。
- 使用 SDK 发送及确认事件、Org1 提交日志与逐块 QSCC 复核。2 秒滑窗内按 Org1 的区块笔数求进块速率，排除配置块。满 2 秒开始、约每秒一次决策，在途配置完成回读前跳过新建议。该窗口速率只用于决策。评分使用包含排空的全程吞吐量。
- 这是 WSL2 原生部署，组长使用 Docker。两者隔离方式、主机算力、初始账本、计时及部分客户端拒绝情况会影响绝对值。对比限定在同机同批次，不能替代组长的正式饱和区间结论。

## 重新采集

以下示例在 Linux 的 KUN 个人分支仓库根目录执行。需要有上述历史提交对象，若是浅克隆，先取回原个人分支的历史。使用独立空目录及可用的本地端口。首次安装还需网络、git、curl、jq、tar、xz、flock、证书和 Python 3.10+。请先保存重要工作，确认内存与磁盘余量。

```bash
set -euo pipefail
repo="$PWD"
base=$(mktemp -d)
git archive 1ff99cdf2fce9919227fb8f7cf108ff6e49475e1 experiments fabric22 .deps/caliper | tar -x -C "$base"
cp benchmark/package.json benchmark/package-lock.json "$base/.deps/caliper/"
(cd "$base" && bash experiments/linux.sh setup && bash experiments/linux.sh check)
mkdir "$base/kun"
cp -r algorithms "$base/kun/"
stopfile="$base/STOP"
run_batch() {
  local batch="$1"
  shift
  sudo systemd-run --wait --collect -p Delegate=yes -p "User=$(id -un)" \
    --setenv="S2_NATIVE_ROOT=$base" --setenv="S2_STOP=$stopfile" --working-directory="$base" \
    /bin/bash "$base/kun/algorithms/strategy_2/lab/run-linux.sh" "$batch" "$@"
  python3 -B -m algorithms.strategy_2.lab.verify --export "$base/runs/$batch" --results "$base/replay"
}
run_batch local03 fixed:300:30 v001:300:60
run_batch local04 fixed:300:30 v002:300:60 v002:200:60 fixed:200:60 v001:200:60 \
    fixed:100:60 v001:100:60 v002:100:60 fixed:300:60
run_batch local05 fixed:300:30 v001:200:60 fixed:200:60 v002:200:60
python3 -B -m algorithms.strategy_2.lab.verify --results "$base/replay"
python3 -B -m algorithms.strategy_2.lab.chart --results "$base/replay"
```

新建的 systemd 服务将 cgroup 管理权只委托给本轮普通用户。脚本验证实际限核，不能建立配额就报错。实验网络在正常结束后释放，原始数据保存在 `$base/runs`，切勿发布包含证书或身份的运行目录。授权启动 systemd 服务时使用管理员权限，Fabric、Caliper 和算法都由普通用户执行。

脚本按实际分批、预热与顺序重做，不复现中断。若出现未决交易，先停止并核对迟到的尾块。`--resume` 仅用于同一批次仍保有原网络且上一轮已有指标文件的情况，置于批次名之前并只传未运行的轮次。它将重核结果另存至 `tail-轮次名`，保留原始轮次。未决仍存在、日志时间不连续或发现服务异常时不得混入后续轮次。

本机复用了相同版本的已安装工具链与 Go 缓存。额外用 Windows 侧监控器约每秒采样可用物理内存和所在卷空间，连续 4 次低于 350 MiB 或空间低于 3500 MiB 时创建停止文件。WSL 内另设 600 MiB 可用内存和 2 GiB 空间保护。若需要中止，可在相同路径创建 `$stopfile`。中断后保留独立现场，先检查资源、日志和端口，换新目录与批次重测。不要把不完整结果并入评分。
