# FedChain 链上实验

本文记录历史环境。新实验使用[独立运行入口](../experiments/README.md)，在本机生成证书、部署链码、生成日程和逐笔对账。旧工作区的原始日志、私钥和部分上游文件未随仓库分发。

作者仓库 eb62d9f6，合并官方 fabric-samples release-2.2 与 on-chain 下的 blockchain-network、chaincode/fedchain、caliper-workspace，以及 off-chain/offchain-server。未连接作者外部服务。Docker 项目 fcrepro22，Fabric 2.2.15，CA 1.5.7，两个组织各一个 Peer，单节点 Raft，mychannel，每块 10 笔，超时 4 秒。10 个逻辑客户端共用 Org1 管理员身份。

## 运行差异

按 start.sh 的默认双组织路径拆步执行，跳过全局清理。通过本地容器转发脚本需要的 localhost 端口。为解决 Docker 构建连接中断，Peer 外部构建器加载副本编译的静态 Go 程序。go.mod 调整为 Go 1.20 和 contract-api-go v1.2.1，排除与 contracts.go 重复定义的 similarity_calculation.go。未改 UpdateLocalModel。外部构建器只供此本地实验，固定读取 builder/fedchain，修改源码后需重编译并重新部署。

Caliper 0.5.0，fabric-network 2.2.20，使用新生成的本地证书、连接配置和部署名 fedchain，去掉全机 Docker 监控。upload.js 与作者原件 SHA256 相同。run01 保留原始 10 workers、30 秒、fixed-load 20。fixed200 仅改为 fixed-rate 200 TPS。两次顺序运行，共用账本。每个 worker 独立从 org1 开始。随机向量、轮次和时间戳来自压测程序，没有联邦训练或分组等待。

## 核查和复跑

以下命令仅适用于备有旧工作区和原始结果的环境。仓库未附带 `verify.py` 与 `schedule.csv`，新实验可在仓库根目录运行 `python experiments/report.py runs/<批次>`。历史 CSV 中 position 从 0 开始，validationCode 0 为有效，11 为 MVCC 读版本冲突。timestamp 为客户端生成时间，不能当作提交时间。

```powershell
python verify.py run01 fixed200
& ./lab.ps1 check
```

复跑时先记下 check 输出的当前高度，再运行 ./bench.ps1 新名称 200，省略 200 即为默认配置。回到本目录执行 node audit.js 起始高度 新名称，期间不要提交其他交易。每个名称应唯一，避免覆盖。不要重复运行 init。

可在本目录运行 docker compose -p fcrepro22 -f fabric-samples/blockchain-network/docker/docker-compose-test-net.yaml -f fabric-samples/blockchain-network/docker/docker-compose-ca.yaml stop 暂停节点，用 start 恢复。转发容器可另用 docker stop fcrepro22-bridge 和 docker start fcrepro22-bridge 管理。永久删除专用容器和账本可运行 ./lab.ps1 down，保留 Docker 镜像和文件。依赖集中在 FedChainRepro/.deps 和本目录。不要公开组织私钥、钱包或整份实验目录。
