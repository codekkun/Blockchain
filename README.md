# FedChainFresh

第 8 步已完成。[当前执行计划](docs/执行计划.md) 第 9A 步 search_001 已完成，search_002 预热安全暂停，旧不限额实验冻结。运行 python -B main.py saturation --capacity 10 --plan-only 仅检查计划，不启动网络或压测。

在项目根目录执行。环境检查只读，Docker 不可达时返回 1。离线测试无需 Docker。

    pwsh -NoProfile -File .\main.ps1 check
    python -B main.py test fixed
    python -B main.py test template

[领取开发包](deliverables/03_algorithms/FedChain-Policy-v1-versioned.zip) · [开发说明](docs/算法开发说明.md) · [接口规范](docs/算法接口规范.md) · [分工](docs/小组成员分工.md)

## 目录边界

| 路径 | 职责 |
|---|---|
| configs/ | common/ 共用参数及按阶段编号隔离的配置 |
| upstream/、runtime/、infra/ | 只读来源、隔离运行副本与凭据、环境和网络脚本 |
| benchmark/、monitor/、controller/ | 压测与追踪、观测、建议校验与实际调容回读 |
| algorithms/、tests/ | 纯决策及共享契约、离线测试与 fixtures |
| experiments/ | 通用调度与检查点、各阶段运行程序，Python 包名可用 stage01_figure7 等 |
| analysis/ | 只读原始数据，按来源批次生成统计、图和报告 |
| results/ | 正式实验与分析结果 |
| artifacts/ | setup/ 安装及历史交接归档、smoke_tests/ 冒烟、debug/ 调试、temp/ 临时产物 |
| deliverables/ | 课程材料与算法开发包，最终材料由 source_index.csv 追溯具体批次 |
| docs/ | 环境、来源、开发规范、实验计划及交接 |

入口只负责流程编排。未来目录按实际运行创建。当前没有正式策略或标定数据。

## 第 3 步

    pwsh -NoProfile -File main.ps1 status
    pwsh -NoProfile -File main.ps1 verify

[构建、部署及维护命令](docs/环境搭建.md) · [部署验收记录](artifacts/setup/step3.json)。固定网络为 fcfresh_test，通道 mychannel，合约 fedchain。部署验证不计入实验数据。

## 第 4 步

[验收报告](artifacts/smoke_tests/20261222_193228/report.md) · [环境与依赖](docs/环境搭建.md)。以下命令在项目根目录运行。

    python -B main.py channel status
    python -B main.py audit 20261222_193228

前者只读复查，后者从本批原始结果重新生成派生表。以下命令会实际发交易或改通道，验收已完成，无需重复。仅在对应测试获授权后串行执行，调容前确认请求排空。运行时配置自动生成，离线冒烟核验要求本轮全部交易均可对账，否则保留现场并报错。

    python -B main.py smoke
    python -B main.py channel 50
    python -B main.py channel 10

smoke 每次创建新时间目录。channel 操作输出独立目录至 artifacts/debug/。首次实测通过同一子程序分段执行，已验证 audit 和 channel status 统一入口，未再次发压。


## 第 5 步

    python -B main.py figure7 --batch batch_001
    python -B analysis/batch1.py

第一条入口只接受显式单批标识，按检查点跳过已完成的组合。放置 results/01_figure7/batch_001/PAUSE 可在当前轮完成后暂停，移走标记后使用同一命令恢复。若中断期间账本已变化，先核查现场，不可强制覆盖。第二条仅复核已完成轮次。见[批次口径](docs/Figure7第一批口径.md)。

## 第 6 步

[第二批口径与隔离](docs/Figure7第二批口径.md)。运行入口为 python -B main.py figure7 --batch batch_002，已完成的轮次按检查点跳过。只读核验原始记录并重建第二批表格可用 python -B analysis/batch1.py batch_002。

## 第 7 步

第二批文件已归档至 runtime/batch_002-channel 和 runtime/batch_002-volumes.json。第三批命令 python -B main.py figure7 --batch batch_003 已完成。仅核对第三批使用 python -B analysis/batch1.py batch_003。Docker 启动后，确认两个 Kind 集群不需要时运行 pwsh -NoProfile -File infra/stop-unused-kind.ps1，仅停止用户指定的两个容器。

## 第 8 步

从根目录运行 python -B analysis/verify75.py 重建汇总表，然后运行 python -B analysis/plots75.py 重建四张图和 200 TPS 配对表。仅重建 summary_001 中派生产物，报告为人工分析。绘图依赖位于 runtime/plot-deps，使用本机微软雅黑，依赖版本见 artifacts/setup/plot-install.log。


## 第 9A 步

[粗搜报告](results/02_saturation/search_001/01_coarse/summary/report.md)。已完成粗搜，停止等待指示。离线测试用 python -B -m tests.test_search9a。仅查看计划用 python -B main.py saturation --capacity 10 --plan-only。新搜索需 --start search_NNN。轮间放置搜索根 PAUSE 暂停，移走后用 --resume search_NNN，仅支持已核实且无未完成尝试的检查点。

历史记录为 search_001 第 9A 步完成，NOT_FOUND。0.5 核历史复核与 0.25 核新测均跟随 300 TPS 目标，未触发补测或细搜。已停止。见[粗搜报告](results/02_saturation/search_001/01_coarse/summary/report.md)。


历史停点为 search_002 / cpu_015 / batch_001，状态 INTERRUPTED。预热持续严重积压，全部 9010 笔最终进块。正式点 0，不自动重试或进入 9B。见[现场报告](results/02_saturation/search_002/01_coarse/summary/report.md)。


search_003 历史预热状态 INTERRUPTED。已改用含排空的全程吞吐量，正式负载固定 300 → 200 → 100。预热触发内存保护，9010 笔全部核验进块，正式实验尚未开始，未进入 9B。见[现场报告及恢复说明](results/02_saturation/search_003/01_coarse/summary/report.md)。


9A 历史记录：search_003 已复用核验后的预热，完成 300、200、100 TPS 各一次。候选 100～200 TPS，建议中点 150 TPS，未执行。WAITING_FOR_APPROVAL，不再续跑 9A。见[正式报告](results/02_saturation/search_003/01_coarse/summary/report.md)。


历史首次尝试：150 TPS，实际 46.17 TPS，6 笔未决。禁止自动重试或推进其他点。见[现场报告](results/02_saturation/search_003/02_fine/batch_001/report_attempt01.md)。


第 9B 步完成。获准重试的 150 TPS、后续 170 和 190 TPS 均跟随输入。复用 9A 的 200 TPS 过载端点。最高观测总进块 189.81 TPS，候选输入范围 190～200 TPS。未进入第 10 步。[细搜报告](results/02_saturation/search_003/02_fine/batch_001/report.md)。


第 10 步历史入口 python -B main.py strategy1。batch_001 状态 INTERRUPTED，独立预热输入未达标，373 笔未决，不可自动重试或切换算法。核验命令 python -B analysis/adaptive1.py。见[现场报告](results/03_adaptive/strategy_1/v001/static_load/batch_001/report.md)。

第 10 步正式批次 batch_002 已完成，无预热。实际输入 200 TPS，全程 187.61 TPS，达成率 93.80%，未确认饱和，停止加压。保留 batch_001，不续跑。仅复核表图用 python -B analysis/adaptive1_formal.py。未进入第 11 步。[正式报告](results/03_adaptive/strategy_1/v001/static_load/batch_002/report.md)

第 11 步 strategy_2.v002 已完成。200、210 TPS 达成率分别为 93.91%、93.87%，无达标下界，未确认饱和区间。执行入口 python -B main.py strategy2 已停止，复核用 python -B analysis/adaptive2.py。未进入第 12 步。[实验报告](results/03_adaptive/strategy_2/v002/static_load/batch_001/report.md)

第 12 步 strategy_3.v001 完成。200 和 210 TPS 达成率分别为 93.79% 和 93.76%。210 TPS 为候选过载，无达标下界，未确认区间。执行入口 python -B main.py strategy3 已停止。复核用 python -B analysis/adaptive3.py。未进入第 13 步。[实验报告](results/03_adaptive/strategy_3/v001/static_load/batch_001/report.md)
