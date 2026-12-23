"""Seal a completed batch; no additional loads or cross-batch inference."""
from .batch1 import *
assert len(rows)==25 and checkpoint['status']=='complete'
assert last==checkpoint['expected']
assert len(list((b/'raw').glob('repeat_*/*/attempt_*')))==25
assert len(list((b/'raw').glob('repeat_*/*/attempt_*/report.html')))==25
def total(k):return sum(row[k] for row in rows)
assert last['height']==7+total('growth')+total('config_blocks')
assert total('sent_total')==total('committed_window')+total('committed_after')
assert total('sent_total')==total('valid_total')+total('mvcc')+total('endorsement_fail')
assert total('confirmed')==total('sent_total')
assert total('timeouts')==total('pending')==0
meta=read(b/'manifest.json')
for group in ('implementation','hashes'):
    for f,h in meta[group].items():assert hashlib.sha256((root/f).read_bytes()).hexdigest()==h,f
meta.update(end=checkpoint['time'],status='complete',count=25,final_ledger=last,final_size=rows[-1]['size'])
(b/'manifest.json').write_text(json.dumps(meta,indent=2))
index=root/'results/batch_index.csv'
with index.open(encoding='utf-8-sig') as f:index_rows=list(csv.DictReader(f))
for item in index_rows:
    if item['batch']==batch and item['stage']=='01_figure7':
        item.update(status='complete',end_utc=checkpoint['time'])
export(index,index_rows)
sums={k:total(k) for k in ['sent_window','sent_total','sent_after','committed_window','committed_after','confirmed','valid_total','mvcc','endorsement_fail','timeouts','pending','uncommitted','growth','config_blocks']}
sums.update(rounds=25,flagged=len(issues),max_input_error_pct=max(abs(100*(r['actual_tps']/r['target_tps']-1)) for r in rows),min_available_mib=min(r['min_available_mib'] for r in rows),max_start_spread_ms=max(r['worker_start_spread_ms'] for r in rows))
export(b/'tables/summary.csv',[sums])
print(sums)
text=f"""# Figure 7 {batch} 验收

**25/25 轮完成。** 仅 {batch}，每种条件一次，无重试。计划见 [plan.csv](plan.csv)，逐轮结果见 [trials.csv](tables/trials.csv)。原始日志、交易、区块、资源采样和 Caliper HTML 报告按 {repeat}、组合、attempt_01 隔离。完整口径见[第一阶段计时口径](../../../docs/Figure7第一批口径.md)。

## 初始化与连续性

冒烟及此前实验数据均未进入本批。新卷初始化后双节点高度 7，10 个客户端逐一核对为空白状态。每轮容量事先回读，窗口内固定。实际新增 {total('growth')} 个业务块，另有 {total('config_blocks')} 个调容配置块未计入业务。结束时双节点高度 {last['height']}、最新哈希一致，最后容量 {rows[-1]['size']}，未追加复位交易。

## 逐笔核验

整轮累计发送 {total('sent_total')} 笔，均在指定 Peer 找到唯一对应交易，全部收到终态。窗口内发送 {total('sent_window')} 笔，边界后发送 {total('sent_after')} 笔。按进块时间统计，窗口内 {total('committed_window')} 笔，窗口后 {total('committed_after')} 笔。两组划分维度不同。每轮确认延迟包括排空期，超时、未决及未进块均为 0。

有效 {total('valid_total')} 笔，MVCC 冲突 {total('mvcc')} 笔，背书策略失败 {total('endorsement_fail')} 笔。无效交易计入总进块量。各轮明细和工具对照见 [Caliper 对照](tables/paper_comparison.csv)。[异常表](tables/anomalies.csv) 保留 {len(issues)} 轮标记，未剔除样本。高冲突见各轮 mvcc_ratio。未更改背书策略。

每轮实际发送速率相对目标最大偏差 {sums['max_input_error_pct']:.3f}%，工作进程最大起点跨度 {sums['max_start_spread_ms']} 毫秒，主机最低可用内存 {sums['min_available_mib']:.1f} MiB。后续复查资源，保留随机向量、时钟和调度波动的限制。本批为第 {int(batch[-2:])} 次独立重复，暂不做跨批统计和饱和判断。

## 本步停点

第 {4+int(batch[-2:])} 步已结束。第 {5+int(batch[-2:])} 步待明确指示，本步停止，不执行下一步。
"""
(b/'report.md').write_text(text,encoding='utf8',newline='\n')
