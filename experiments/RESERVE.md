# 复跑与复核峰间保留实验

本页说明 `reserve-01`。研究问题、策略规则和统计判据见[实验前提交的方案](../docs/plans/reserve-01.md)。命令均从仓库根目录执行。**阅读和复核结果无需 Fabric。** 准备课堂演示时，先用本地浏览器打开 `demo/index.html`，保留整个 `demo` 目录。

训练节点从平峰转到集中提交的演示见[八组升峰实验](../docs/results/rush-01/README.md)和[更短固定超时对照](../docs/results/short-01/README.md)。四项研究各自建网和计分，不能把不同批次的成绩合在一起排名。

## 只复核已发布的数据

Python 3.10 或更高版本即可，不依赖第三方 Python 包。在 Linux 上把 `python` 替换为 `python3`。

~~~bash
python experiments/compare_study.py --check
python experiments/replay_study.py --batch reserve-01-waves-r1
python experiments/replay_study.py
python experiments/drain.py check
python experiments/plot_study.py --check
python experiments/rush_results.py
python experiments/rush_results.py --challenge
python experiments/build_demo.py --check
python experiments/build_demo.py --standalone runs/FedChain-Lab.html
~~~

- 第一条检查研究计划、负载段、决策时刻、账本边界与样本，重新生成配对差、符号翻转结果和候选排名，逐行与发布表比较。
- 第二、三条分别复核一个批次和全部交易。按工作进程和序号重建机构键，按区块及块内顺序重放有效写入，对每一秒、每一阶段和整轮重新计算延迟与吞吐量。解压在内存中完成。
- 第四、五条检查补充实验全部 64 轮，重新计算旧数据中的峰首差距，核对报告中的四张图表。
- 第六、七条分别核对 24 轮升峰实验与 9 轮短超时对照的逐笔数据、切换、入围区间与候选登记。
- 最后两条检查网页内置数据并生成单文件演示。单文件含脚本、图表和数据，可单独拷走，打开时不请求远端服务。只有生成演示文件需要 Python，观看时不需要。
- 公开记录保留计算所需的数值。全部交易 ID、原始载荷、机器路径、证书和客户端连接配置不随压缩记录发布。示例交易 ID 见 `cases.json`。公开表可核对计算和版本关系，不能代替对原始 Fabric 区块签名和每条日志的独立取证。

## 建一条本地真实链

### Linux / WSL2

实测环境为普通用户的 Ubuntu 22.04 x86_64、Python 3.10、Fabric 2.2.15、Go 1.21.6、Node.js 20.19.5、jq 1.7.1、Caliper 0.5.0。脚本需要 Git、Bash、Python 3.10+、curl、tar、xz、flock 和常用 GNU 工具。推荐在 Linux 用户目录的本地文件系统中 clone，避免逐笔日志跨 Windows 文件系统写入。用 Git 检出完整仓库，直接解压源码包仅适合离线复核。

~~~bash
git clone --branch codex/fedchain-lab https://github.com/codekkun/Blockchain.git
cd Blockchain
bash experiments/linux.sh setup
bash experiments/linux.sh check
bash experiments/linux.sh quick.py
~~~

`setup` 只在当前仓库 `.deps/` 下准备程序和依赖。首次下载四个工具包，按脚本中固定的 SHA-256 核验文件，解包后执行 `npm ci --ignore-scripts` 和 Go 模块下载与验证。它会更新本仓库 `.deps/caliper/node_modules`，不要与其他部署同时执行。脚本不改全局 PATH，不用管理员权限。四个归档的链接、文件名与校验值见 [linux.sh](linux.sh)，已有原始归档可按同名放入 `.deps/native/files/`。依赖锁定用于重现实验，旧版工具仅用于隔离的课程环境。

`check` 检查运行账户、二进制版本和本机回环端口。需空闲的 TCP 端口为 7050、7051、7052、9051、9052、19440、19441、19442。网络使用 TLS，两个 Peer 和一个排序节点在当前用户下运行，不用 Docker。每批独占端口，勿并发运行。请确认宿主机和虚拟磁盘都有足够空间。短测与正式轮次的脚本底线分别为 1 GiB 和 2 GiB，完整实验还要保存 18 批原始记录、临时账本和依赖缓存，应额外预留空间。WSL2 下须保持宿主机运行，避免休眠。

### 现场短测

`quick.py` 新建独立网络，以 100 TPS 发出 1,800 笔请求。发压阶段持续 18 秒，此外还有部署、编译、同步和验收时间。第 4 秒开始把每块上限从 10 笔调到 50 笔，打包超时从 4 秒改为 200 毫秒。第 11 秒开始恢复原配置。实际生效时刻由配置块决定。

发压和对账完成后，脚本会分别在两个 Peer 调用 `GetLocalModelMetaInfo`。默认查询模拟机构 `org21`，也可执行 `bash experiments/linux.sh quick.py --org org9`，可选范围为 `org0` 到 `org99`。这 100 个键属于业务数据。真实网络使用两个组织，每个组织一个 Peer。脚本检查两次读取的完整返回值、查询前后账本是否变化，并将当前和前驱模型标识与最后两笔有效登记核对。读回结果在验收后才导出。

1. 记下命令最后打印的 `runs/switch-…/short-replay.json` 文件路径。WSL2 下可在该目录用 `explorer.exe .` 打开文件管理器。
2. 在浏览器的“实链短测”页选择该文件。页面在本机重新计算每块装载笔数、验证结果与回执延迟。文件不会上传。内置样例与现场输入都独立于 108 轮正式实验。
3. 检查同目录 `trials.csv` 和 `01-W3-10-100/` 中的 `switches.json`、`readback.json`。若保留了已完成的原生短测，例如 `runs/demo-switch`，可以执行 `python3 experiments/quick.py --from-run runs/demo-switch` 重新核验并导出，无需再次启动网络。旧样本没有保存查询结果时，页面只展示交易和配置。

出现失败时先检查控制台、该轮的 `caliper.log` 和 `.native-lab/` 节点日志。完成并核验以后自动清理该批的临时部署与账本。使用底层入口 `bash experiments/linux.sh run.py switch demo-switch --seed 42 --keep-ledger` 可以保留单批部署文件，原生模式的进程仍随命令退出。

已有对应版本工具链时，也可把各二进制放进当前进程的 PATH、在 `.deps/caliper` 安装锁定的 npm 包并设置 `FEDCHAIN_NATIVE_CONFIG` 指向 Fabric 二进制发行包中包含 `orderer.yaml` 的 `config` 目录，然后直接使用 `python3 experiments/study.py` 等入口。未设置这个变量时走原有 Compose 部署，见[旧实验操作说明](README.md)。两个后端的时钟及日志观测点不同，结果分开报告。

### 按预设日程测量

初次尝试可以只跑同步短峰的一次重复。六种策略各运行 100 秒，另有建网、等待回执和对账开销。

~~~bash
bash experiments/linux.sh study.py plan trial --scenarios waves --reps 1
bash experiments/linux.sh study.py run trial --scenarios waves --reps 1
python3 experiments/study.py report trial --scenarios waves --reps 1 --dest runs/trial-report
~~~

正式全量对照如下。三种场景、六种策略、六次重复。18 批按顺序运行，发压时间共 3 小时，另需建网和审计时间。每批使用独立账本，各轮在同一批次内连续写入。现场演示建议用离线回放，避免把全量实验放进答辩时间。

~~~bash
git status --short
bash experiments/linux.sh study.py run local
python3 experiments/study.py report local --dest runs/local-report
python3 experiments/evidence.py runs/local-report runs
python3 experiments/clock_check.py runs/local-report --export runs
python3 experiments/replay_study.py runs/local-report --export runs
python3 experiments/compare_study.py runs/local-report
python3 experiments/compare_study.py runs/local-report --check
python3 experiments/build_demo.py --directory runs/local-report --standalone runs/my-run.html
~~~

- 默认种子为 `20261221`。每次重复配平策略位置和相邻次序。更换名称可重新采集，重复使用已完成的名称只会重新核验已有数据。设置 `FEDCHAIN_RUNS` 时，命令中的结果路径也要对应修改。
- 正式采集要求 Git 工作树干净。跑同一研究的各批必须保持采集代码、锁文件、链码构建和运行环境一致。精确采集版本为 [5680e5a](https://github.com/codekkun/Blockchain/tree/5680e5a99587fbefb5a802283d7b885628d4eb33)，当天先固定代码，再在独立检出目录测量。后续分支新增了安装、恢复、复核和演示工具。使用采集提交时可从本分支调用导出脚本，传入原始目录绝对路径。
- `study.py report` 在本地从原始日志重新生成逐笔表，并验证提交区块、版本和控制决策。每次重跑该命令后，都要依次重跑 `evidence.py`、`replay_study.py --export` 和 `compare_study.py`，以保持派生数据一致。短批也可以重放，但最后的候选排名与发布演示需要完整 108 轮。
- 原生模式下，客户端发送、回执、控制器和 Org1 日志接收时间共用主机单调时钟。原始日志保留节点墙钟时间，以便定位问题。请勿把不同主机的单调时钟直接相减。比较以每笔实际发送时间为准，不用 Caliper 整轮 TPS 代替按时登记数。

### 独立复跑停发对照

参见[补充方案](../docs/plans/drain-01.md)。每次重复包含八轮。先结束其他实验网络，再从同一份干净检出运行。

~~~bash
bash experiments/linux.sh drain.py plan followup
bash experiments/linux.sh drain.py run followup
python3 experiments/drain.py report followup --dest runs/followup-report
python3 experiments/drain.py check --dest runs/followup-report
python3 experiments/clock_check.py runs/followup-report --export runs
~~~

需要把两项本地研究放进同一份演示时，可执行以下命令。只指定自采主实验目录时，页面隐藏尾块对照，避免混用发布版补充实验。实链短测始终独立，可在页面中导入新数据。

~~~bash
python3 experiments/build_demo.py --directory runs/local-report --supplement runs/followup-report --standalone runs/combined.html
~~~

补充实验的测量提交为 [5303680](https://github.com/codekkun/Blockchain/tree/5303680e69e5cf0b6a5de517460908e4b81b5134)。该实验使用稳定的 100 TPS 输入，按每个工作进程的序号 41 到 130 计分。不能把额外两秒的输入计作更多按时生效的登记。若只试跑一批，可给 `run followup` 加 `--reps 1` 并查看 `runs/followup-r1/cohorts.csv`。全量汇总要求八批完整通过。

### 计时诊断

`clock_check.py` 使用原生模式下保留的 Peer UTC 日志与单调接收时间，按轮次汇总每对相邻区块的时间变化。它检查两种计时是否出现负间隔。UTC 倒退仅记录，接收时钟倒退会使核验失败。已发布数据可用 `python experiments/clock_check.py` 和 `python experiments/clock_check.py docs/results/drain-01` 检查表格范围与一致性。若要重算原始 UTC 间隔，需要保留本地原始日志并传入 `--export`。

## 处理中断

程序在清理前检查整批结果。先保留现场，查看 `.native-lab/batch.json` 是否指向预期批次，检查节点日志和最后一轮的客户端记录。完整批次在下一次执行同名命令时自动复核。若某一轮发压中止，以整个批次为单位重新采集，避免把新旧账本拼在一起。

例如 `local-waves-r2` 在中途停止，确认所有实验进程都已退出后执行以下命令。该操作显式要求单一场景和重复编号。

~~~bash
bash experiments/linux.sh study.py archive local --scenarios waves --reps 2
bash experiments/linux.sh study.py run local
~~~

停发对照可以用 `bash experiments/linux.sh drain.py archive followup --reps 2` 归档中断的第二批，再运行同名研究。对 `quick.py` 短测，先保存并检查失败日志，在新的干净目录重新运行即可。

`archive` 只处理与当前原生网络归属、计划相符且尚未完整验收的一批。已完成的其他批次保持不变。失败数据移动到 `runs/excluded-*`，原部署保存在 `.study-archive/` 私有目录。该目录含实验身份文件，不能发布。报告应列明排除原因和重跑范围。若有其他进程占用端口、存在未知部署文件或已经生成完整高度表，脚本会拒绝移动。首次建网在写出计划前失败时，应先排查安装环境和归属，不要用别的批次覆盖现场。

只发布经过字段筛选的派生结果。不要上传 `.lab/`、`.native-lab/`、`.study-archive/` 或整个 `runs/`。原生模式和 Compose 模式的管理命令不可混用。
