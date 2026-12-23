# 第 5 步 · Figure 7 第一批

## 边界与隔离

仅 batch_001、repeat_01，一次组合一次有效执行。25 个容量与目标 TPS 配对见 results/01_figure7/batch_001/plan.csv。使用 Python random.Random(71101) 对容量外层、速率内层的笛卡尔积洗牌。参数文件预留后续不同种子，不启动后续批次。种子只确定顺序，作者 Math.random、时间戳与进程调度仍有随机性。论文只作为比较对象，未披露的计时起点、预热、冷却与初始化细节无来源，以下为本地约定。

第 4 步的三个 fcfresh_ 原卷保留，最后高度 931。第 5 步换用 fcfresh_f7b001_ 前缀的新账本卷，沿用本项目组织身份、系统创世块、通道创建交易模板和已核验的同一链码包，独立生成通道块和初始化交易。Docker 镜像自带匿名卷，挂载检查按 production 目标路径核对。新通道起始高度 7，双 Peer 最新哈希相同、全局状态与原初始化一致，逐一核查两端 org0 至 org9 的轮次和模型哈希为零且向量为空。容器与主机端口复用，旧网络不会同时处理流量。runtime/active-volumes.json 和 runtime/active-channel/ 对应当前账本，切勿自行移除或重跑初始化。

批内复用账本，每轮核对前一轮结束哈希，容量有变化才实际提交，回读两项字节限制、4 秒 BatchTimeout 和 MaxMessageCount。只读查询用于预检，不额外写入预热交易。每轮重启 Caliper 客户端，结束后再等 5 秒并核对排空、双节点及原始区块。下一批应从同样的全新初始化条件开始。

## 计时与指标

由 myAssetBenchmark.yaml 生成 fixed-rate，合约 fedchain，10 进程均分目标，维持原上传脚本、10 个客户端轮询与 100 维随机向量。Caliper 0.5.0 对接 fabric-network 2.2.12，Gateway 默认背书和确认等待各 60 秒。SDK submit 为发送，完成或抛出含链上验证状态的异常为有效或无效确认。未使用 CIFAR-10。窗口起点 t0 是十个 Caliper worker 的 getRoundStartTime 最小值，统一半开窗 [t0,t0+30000ms)。worker_start_spread_ms 记录各进程起点跨度。固定速率循环在等待前判断时长，可能在边界后仍发出尾笔。sent_after 是这些真实尾笔，committed_after 是窗口结束后进块的本轮交易，两者可能重叠，不能相加。主指标按进块时刻切窗，延迟包括所有确认及排空期。

- actual_tps = sent_window / 30。total_block_tps = committed_window / 30，valid_window_tps 只计 VALID。提交时刻取指定 peer0.org1.example.com 的 mychannel CommitLegacy UTC 日志，排空后用该 Peer 的 QSCC 逐块核对交易 ID、合约、方法及状态。配置块和其他轮不进入业务结果。
- latency_s 是所有已确认交易各自耗时的算术平均值，单位秒。coverage 是确认数除以总发送数。mvcc_ratio 为整轮 MVCC 笔数除以整轮进块业务笔数。窗口后排空与最后发送后等待分别记录。CPU 与内存是窗口内主机秒采平均值，min_available_mib 含整轮准备和排空期。日志有毫秒分辨率和跨系统时钟偏差的限制。
- Caliper 的 report.js 以首笔创建到末笔创建计算发送率，以首笔创建到最后完成计算整轮吞吐量，分子均含成功和失败。平均成功延迟仅统计成功样本，保留报告原精度。不得直接替代两个主指标。
- 高冲突轮和背书策略失败均保留。异常表标注背书失败、确认缺口或实际发送偏差等，5% 在本批只作排查标记，不筛除数据，不作饱和判断。试验仅第一重复，不能据此推断统计显著性、饱和区间或算法效果。

## 文件和复核

原始文件位于 raw/repeat_01/<case>/<attempt>/，run.json 为命令、时间、版本与参数摘要。transactions.csv、blocks.csv、seconds.csv、resources.csv、ledger.json 和 report.html 分别对应交易、区块、每秒、主机资源、QSCC 解码及 Caliper 原报告。pre/post 与 change 保存读取和调容证据。仅在本机保存，不对外分发日志与配置证书。运行 python -B analysis/batch1.py 仅按已完成检查点复核并重建表格。检查点以批内 case 去重，异常现场需先核对链上状态，完整执行后的审计故障只恢复核验，不重新发送。
