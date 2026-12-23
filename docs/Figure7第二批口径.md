# 第 6 步 · Figure 7 第二批

仅 batch_002、repeat_02。沿用[第一批的窗口、负载及指标定义](Figure7第一批口径.md)，不合并两批结果。配置取 configs/01_figure7/figure7.json 中的第二个种子 71102，容量外层与速率内层组成 25 个条件，使用 random.Random(71102).shuffle 在开跑前写入 plan.csv。随机顺序只控制组合顺序，不固定作者向量和系统调度。

## 账本隔离与配置

切换前 Org1 和 Org2 高度 5185，哈希与 batch_001 的检查点一致。第一批三个 fcfresh_f7b001_ 账本卷保留，通道文件与挂载说明保存在 runtime/batch_001-channel/、runtime/batch_001-volumes.json。第二批使用 fcfresh_f7b002_ 前缀独立卷，仍使用 runtime/active-channel/ 和 runtime/active-volumes.json 指向当前批。不得重跑初始化或删除历史卷。构建流程见 infra/init-batch2.ps1，日志见 artifacts/setup/init-batch2.log。

两批使用相同创世块、通道创建模板、合约包与组织证书。独立创建 mychannel 后初始化，双 Peer 高度 7，初始容量 10。全局状态与第一批相同，两个 Peer 的十个客户端均为模型哈希 0、轮次 0、空向量。新通道块哈希可与第一批不同。预热仅只读检查，批内复用账本。各轮变更容量后回读，确认节点同步，每轮发送期 30 秒，排空并额外冷却 5 秒，不在轮内调容。主指标为指定 Peer 在统一窗口内提交的本轮业务交易总数除以 30，以及包括排空在内的全部有效或无效确认平均延迟。Caliper 口径单列。

## 复核

运行 python -B analysis/batch1.py batch_002 仅基于已完成检查点重新核对第二批。文件名保留第一批历史名称，由显式参数选择本批。原始结果见 results/01_figure7/batch_002/raw/repeat_02/。分析入口、运行程序及版本引用见 config_snapshot/source/ 与 manifest.json。第一批接口适配前的脚本备份在 artifacts/setup/batch1-source/。
