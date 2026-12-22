# FedChain · dev 分支评审

评审版本为 [551b321](https://github.com/codekkun/Blockchain/commit/551b321c23a36bdf933011f8eb592c114131a496)，提交于 2026-12-19。[相对默认分支 Cui](https://github.com/codekkun/Blockchain/compare/ee8da3beaa1cf773d7988ba4b0a5c523493799fa...551b321c23a36bdf933011f8eb592c114131a496)，dev 领先 8 个提交，涉及 80 个文件。本文聚焦新增实验框架、P2 数据和下一轮实验设计。

**结论**　作为课程实验，已具备完整的阶段性成果。最有说服力的贡献是区分了进块、有效写入和限时有效写入，并用不同负载解释了三者为何会分离。V1 直接扩容改善了旧反馈在短突发下的表现。现有数据尚不足以支持“在线调整优于调优后的固定配置”。建议保留这项负结果，先测清短峰损失和固定配置的能力，再决定是否投入 V2、V3。

## 1　值得保留的设计

- **对照组能解释原因。** 100 TPS、每块上限 10 笔时，十个进程同步写同一批键的 W1，最终有效率为 10%。错开键的 W2 为 74.25%，按进程分配互不重叠键池的 W3 为 100%。W4 改为每轮每键只写一次后，10 笔组在 200 TPS 输入下仍只提交 171.78 TPS，三轮均持续积压。由此可以区分同键冲突和提交积压。[P0 分组结果](https://github.com/codekkun/Blockchain/blob/551b321c23a36bdf933011f8eb592c114131a496/docs/results/p0-01/groups.csv#L2-L4) · [W4 补测](https://github.com/codekkun/Blockchain/blob/551b321c23a36bdf933011f8eb592c114131a496/docs/results/saturation-01/capacity.csv#L2-L8)
- **逐笔核对比客户端统计更有解释力。** 代码从请求计划、交易 ID 和区块读写集复核提交结果，分开统计客户端超时与链上状态。初始化改用交易时间戳，并补了两次初始化状态一致性测试。[对账逻辑](https://github.com/codekkun/Blockchain/blob/551b321c23a36bdf933011f8eb592c114131a496/experiments/audit.py#L124-L151) · [区块解析](https://github.com/codekkun/Blockchain/blob/551b321c23a36bdf933011f8eb592c114131a496/experiments/blocks.js#L25-L43) · [链码测试](https://github.com/codekkun/Blockchain/blob/551b321c23a36bdf933011f8eb592c114131a496/fabric22/fabric-samples/chaincode/fedchain/go/clients_test.go#L14-L55)
- **结果有边界。** P1 短测与 P2 探索分开，报告保留了固定 30 笔在长高峰中的异常轮次。范围限于本机单节点 Raft、两组织、W3 重复登记和 4 秒打包超时。这里测量模拟模型登记，未测联邦训练或聚合效果。[实验报告](https://github.com/codekkun/Blockchain/blob/551b321c23a36bdf933011f8eb592c114131a496/docs/FedChain实验结果与后续计划.md#L326-L374)

## 2　从公开数据复算

排除两轮 `probe` 后，P2 共 30 轮。含预热的 855,000 笔请求中，693,375 笔有效，158,073 笔发生 MVCC 版本冲突，3,552 笔未进块，合计与总量相符。共记录 94 次切换。[逐轮数据](https://github.com/codekkun/Blockchain/blob/551b321c23a36bdf933011f8eb592c114131a496/docs/results/dynamic-01/trials.csv) · [切换记录](https://github.com/codekkun/Blockchain/blob/551b321c23a36bdf933011f8eb592c114131a496/docs/results/dynamic-01/changes.csv)

下表为每组 3 轮均值。有效 TPS 按观测窗内的提交时间计算。1 秒内有效 TPS 按窗内发出的请求计算，允许在窗后提交。低负载 P95 仅统计低负载阶段发出并成功收到回执的请求，再对三轮分位数取均值。[计算代码](https://github.com/codekkun/Blockchain/blob/551b321c23a36bdf933011f8eb592c114131a496/experiments/analyze_dynamic.py#L41-L65) · [分组数据](https://github.com/codekkun/Blockchain/blob/551b321c23a36bdf933011f8eb592c114131a496/docs/results/dynamic-01/groups.csv#L2-L11)

| 策略 | 短突发有效 TPS | 短突发 1 秒内有效 TPS | 持续高峰有效 TPS | 持续高峰 1 秒内有效 TPS | 持续高峰轨迹的低负载 P95 |
|---|---:|---:|---:|---:|---:|
| 固定 10 | 40.85 | 24.26 | 41.61 | 36.13 | 12,687 ms |
| 固定 30 | **149.54** | **149.43** | 145.69 | 144.78 | 334 ms |
| 固定 50 | 149.24 | 149.05 | **148.09** | **147.89** | 549 ms |
| 原反馈 | 102.50 | 93.62 | 142.06 | 139.97 | **134 ms** |
| V1 | 136.05 | 131.73 | 144.29 | 142.87 | 190 ms |

短突发下，V1 比原反馈的全部业务提交速率只高 1.65 TPS，但有效 TPS 高 33.55。三轮合计少了 17,224 笔 MVCC 冲突和 814 笔未进块，合计多生效 18,038 笔。相对固定 30 笔，V1 三轮的 1 秒内有效 TPS 分别低 13.52、17.94、21.63。持续高峰下，V1 的有效 TPS 相对原反馈一轮下降、两轮上升，平均仅提高 1.57%。[配对差值](https://github.com/codekkun/Blockchain/blob/551b321c23a36bdf933011f8eb592c114131a496/docs/results/dynamic-01/pairs.csv)

**可能有研究价值的权衡**　持续高峰轨迹中，V1 比固定 30 笔少 1.91 个限时有效 TPS，低负载回执 P95 却短约 144 ms。短突发轨迹中，这项延迟优势也消失了，V1 为 565 ms，固定 30 为 338 ms。下一步可以明确低负载允许等待多久，再比较各组能完成多少限时有效登记。

### 短突发的 9,557 笔差距在哪里

每组 3 轮，每轮 180 秒、27,000 笔观测窗内发出的请求。下表按**发出时刻**分组，统计 1 秒内验证通过的笔数。[高峰分段](https://github.com/codekkun/Blockchain/blob/551b321c23a36bdf933011f8eb592c114131a496/docs/results/dynamic-01/high_intervals.csv) · [分负载统计](https://github.com/codekkun/Blockchain/blob/551b321c23a36bdf933011f8eb592c114131a496/docs/results/dynamic-01/phases.csv)

| 发出时段 | 固定 30 | V1 | 固定 30 减 V1 |
|---|---:|---:|---:|
| 每次高峰的第 0–5 秒 | 14,873 | 6,204 | **8,669** |
| 第 5–10 秒 | 14,860 | 14,782 | 78 |
| 第 10–15 秒 | 14,963 | 15,000 | −37 |
| 全部低负载时段 | 35,997 | 35,150 | 847 |
| 合计 | **80,693** | **71,136** | **9,557** |

- 两组在峰首 5 秒均发出 15,000 笔请求。V1 有 6,824 笔版本冲突、165 笔未进块、1,807 笔最终有效但耗时超过 1 秒。这三类问题需要分开看。固定 30 笔共有 127 笔未能在 1 秒内生效。
- 峰首差距占整轮净差距的 **90.71%**。其中，每轮第一次高峰合计差 2,687 笔，后续三次高峰合计差 5,982 笔。保持峰间容量主要影响后续高峰，第一峰应单列。该分解只描述损失发生的时段，无法把差距全部归因于配置提交。
- 原报告的 96.98% 衡量的是 V1 自身在高峰内发出且最终未生效的请求中，前 5 秒所占比例。这里的 90.71% 衡量两个策略在整个观测窗内的限时有效笔数差距，两者分母不同。

## 3　下一次长测前的修复清单

### 优先修复 · 动态批次先做跨轮校验，再清理账本

[批次入口](https://github.com/codekkun/Blockchain/blob/551b321c23a36bdf933011f8eb592c114131a496/experiments/run.py#L386-L406)在网络上下文内执行 `measure` 和 `report`。[动态报告](https://github.com/codekkun/Blockchain/blob/551b321c23a36bdf933011f8eb592c114131a496/experiments/report.py#L120-L134)做了逐轮对账和配对检查，跨轮高度、哈希衔接和读版本重放留到后续的 [combine](https://github.com/codekkun/Blockchain/blob/551b321c23a36bdf933011f8eb592c114131a496/experiments/analyze_dynamic.py#L213-L232)。此时 [batch_network](https://github.com/codekkun/Blockchain/blob/551b321c23a36bdf933011f8eb592c114131a496/experiments/lab.py#L123-L131) 默认已删除账本卷。若中断重试留下额外区块，导出的日志仍在，但可能已无法向原链补取缺块。

**建议**　抽出单批校验函数，清理前和离线合并时共用。让 [动态入口](https://github.com/codekkun/Blockchain/blob/551b321c23a36bdf933011f8eb592c114131a496/experiments/dynamic.py#L40-L55) 支持单批 `--keep-ledger` 排查。测试中模拟多出一块、读版本错配，断言两者均阻止清理且不丢失批次所有权。

### 优先修复 · 验证控制器观测覆盖率

[在线采样与回放](https://github.com/codekkun/Blockchain/blob/551b321c23a36bdf933011f8eb592c114131a496/experiments/feedback.py#L63-L127)会跳过缺样时刻。回放能重算已有决策，但未限制首尾覆盖和相邻观测间隔。独立模拟中，195 秒的 V1 只保留第 2.25 秒一条合法低负载观测、零切换，`verify()` 仍通过。另一次模拟中，4.9 秒和 40 秒的两次扩容建议也被当作连续命中。这是代码验收缺口，不能据此认定公开批次曾经漏采。

**建议**　记录每次跳过及原因，按目标采样周期预先规定最大空档，超限清空连续命中，截断的观测记录不得通过完整验收。补充单条记录、长空档、截断末尾、恢复后重新计数四类测试。

### 提高复现性 · 让运行版本可检出

[四批环境记录](https://github.com/codekkun/Blockchain/blob/551b321c23a36bdf933011f8eb592c114131a496/docs/results/dynamic-01/environment.json#L1-L35) 中的 `git` 均为 [4056b87](https://github.com/codekkun/Blockchain/tree/4056b8726e27239192d6f8599ab5d33d4abfc93c/experiments)，该提交不含 `dynamic.py` 和 `feedback.py`。三批 P2 的 `dynamic.py`、`feedback.py`、`run.py` 文件摘要均与本次检查的 `551b321` 一致，最终分析清单中的六个脚本也一致。P1 的 `feedback.py`、`run.py` 和 `dynamic_stats.py` 摘要另有差异。

**建议**　先提交代码，运行后另交数据。[生成清单](https://github.com/codekkun/Blockchain/blob/551b321c23a36bdf933011f8eb592c114131a496/experiments/run.py#L309-L319)时记录工作区修改状态，若有未提交改动，保留经过检查的源码差异或脚本快照。把 `run.py` 加入[动态续跑一致性检查](https://github.com/codekkun/Blockchain/blob/551b321c23a36bdf933011f8eb592c114131a496/experiments/run.py#L409-L425)，让批中与批间的检查口径一致。

### 提高代码质量 · 链码错误处理、文档与自动测试

- [GetLocalModelMetaInfo](https://github.com/codekkun/Blockchain/blob/551b321c23a36bdf933011f8eb592c114131a496/fabric22/fabric-samples/chaincode/fedchain/go/contracts.go#L168-L174) 忽略 JSON 解析错误，[UpdateLocalModel](https://github.com/codekkun/Blockchain/blob/551b321c23a36bdf933011f8eb592c114131a496/fabric22/fabric-samples/chaincode/fedchain/go/contracts.go#L234-L247) 覆盖读取和序列化错误。这是沿用的旧逻辑。明确允许 W4 首写新键，对已有坏记录或读取失败应立即返回错误。测试二次登记的前驱哈希及失败时不写入。
- [README 首页](https://github.com/codekkun/Blockchain/blob/551b321c23a36bdf933011f8eb592c114131a496/README.md#L1-L18) 仍先展示 Cui 分支的 75 秒旧实验。建议把 P2 对照表、最新结果链接、复跑与测试入口放在首屏，历史材料下移。仓库内已有 47 个 Python 测试和 3 个 Node.js 测试，可在 GitHub Actions 的每次 PR 上运行，再增加 Go 默认构建和实验构建两组测试。

## 4　建议的下一轮实验

先做一组小规模诊断，再决定是否投入完整验证。保留计划中的切换成本测量，补充以下对照。

1. **只改缩容目标。** 用相同轨迹、种子、发压配额，配对比较 V1 峰后回到 10 笔、峰后保持 30 笔。两组都从 10 开始，保持扩容阈值和冷却时间相同。将第一峰与后续高峰分开，分段记录决策前、决策至配置提交、提交后恢复三段的限时有效笔数。
2. **加入有竞争力的固定方案。** 同批保留固定 30、50 笔的 4 秒配置，再加 50 笔、200 ms。当前 [静态初筛](https://github.com/codekkun/Blockchain/blob/551b321c23a36bdf933011f8eb592c114131a496/docs/plans/p1-screen-01.md#L1-L30) 未覆盖动态轨迹的 100 TPS 低段，建议直接在两条动态轨迹上进行对照。[日程](https://github.com/codekkun/Blockchain/blob/551b321c23a36bdf933011f8eb592c114131a496/experiments/dynamic.py#L35-L37)和[回放](https://github.com/codekkun/Blockchain/blob/551b321c23a36bdf933011f8eb592c114131a496/experiments/feedback.py#L97-L103)目前都要求 4 秒，需要按策略分别校验。
3. **冻结评价规则。** 主指标用 1 秒内有效 TPS，同时预先定义低负载 P95 约束，公开失败率、切换次数和每轮配对差值。固定 30 在短突发下已达 80,693 / 81,000，余量只有 307 笔。若它仍满足延迟目标且表现稳定，应明确推荐它适用的场景。
4. **独立验证时改变到达方式。** [发压时间表](https://github.com/codekkun/Blockchain/blob/551b321c23a36bdf933011f8eb592c114131a496/experiments/pace.js#L12-L19)让 10 个进程共享同一组计划偏移，250 TPS 时每 40 ms 计划发出一批 10 笔。增加进程错峰组，并同步修改[时间表核对](https://github.com/codekkun/Blockchain/blob/551b321c23a36bdf933011f8eb592c114131a496/experiments/audit.py#L35-L57)。按整轮分析配对差值，平衡策略执行顺序，避免把同轮的四次高峰当成独立重复。

## 5　验证范围

本次检查使用独立检出的 dev 副本，只读复算公开 CSV，未更改远程仓库。Python 3.14.4 下 `python -m unittest discover -s tests` 通过 47 项，Node.js 20.9.0 下 `node --test tests/workload.test.js` 通过 3 项。没有启动 Docker 或重跑 Fabric。原始逐笔日志未随仓库发布，无法独立重放历史账本。当前环境未预装 Go，临时获取工具链未成功，未执行 Go 测试。

### 如何复核 90.71%

从该版本的仓库根目录运行下面的 Python 代码，只需标准库。输出的四项依次为发出总数、限时有效总数、峰首 5 秒发出数和峰首 5 秒限时有效数。

```python
import csv
from pathlib import Path

root = Path("docs/results/dynamic-01")

def burst(file, policy):
    with (root / file).open(encoding="utf-8", newline="") as f:
        return [r for r in csv.DictReader(f)
                if r["scenario"] == "burst" and r["policy"] == policy]

def totals(rows):
    return [sum(int(row[k]) for row in rows) for k in ("sent", "valid1000")]

def counts(policy):
    runs = burst("trials.csv", policy)
    peaks = [r for r in burst("high_intervals.csv", policy)
             if float(r["onsetSec"]) == 0]
    assert len(runs) == 3 and len(peaks) == 12
    return totals(runs) + totals(peaks)

fixed, v1 = counts("Fixed-30"), counts("V1")
print(fixed, v1)
assert fixed[::2] == v1[::2] == [81000, 15000]
print(f"{(fixed[3] - v1[3]) / (fixed[1] - v1[1]):.2%}")
```
