"""Read-only validation of checked attempts. No cross-batch aggregation."""
import json,csv,statistics,sys,hashlib,collections,datetime
from pathlib import Path
root=Path(__file__).resolve().parents[1]
batch=sys.argv[1] if len(sys.argv)>1 else 'batch_001'
if batch not in ('batch_001','batch_002','batch_003'):sys.exit('unknown batch')
repeat='repeat_'+batch[-2:]
b=root/'results/01_figure7'/batch
def read(p):return json.loads(p.read_text(encoding='utf8'))
def records(p):
    with p.open(encoding='utf8') as f:return list(csv.DictReader(f))
def export(p,rows):
    with p.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]))
        w.writeheader();w.writerows(rows)
checkpoint=read(b/'checkpoint.json')
plan=records(b/'plan.csv')
assert checkpoint['done']==[r['case'] for r in plan[:len(checkpoint['done'])]]
seen=set()
rows=[];issues=[];last=read(b/'config_snapshot/height1.json')
for r in plan[:len(checkpoint['done'])]:
    key=r['case']
    attempts=[p for p in (b/'raw'/repeat/key).glob('attempt_*') if (p/'run.json').exists() and read(p/'run.json')['status']=='complete']
    assert len(attempts)==1
    d=attempts[0];s=read(d/'summary.json')
    size=int(r['size']);target=int(r['target'])
    run=read(d/'run.json')
    assert run['config_sha256']==hashlib.sha256((d/'benchmark.yaml').read_bytes()).hexdigest()
    assert f'tps: {target}\n' in (d/'benchmark.yaml').read_text()
    assert last==read(d/'check/peer1.json')
    pre=read(d/'pre/peer1.json');post=read(d/'post/peer1.json')
    assert pre==read(d/'pre/peer2.json') and post==read(d/'post/peer2.json')
    changed=pre['height']-last['height']
    assert changed==int((d/'change').exists())
    last=post
    for stage in ['pre','post']:
        v=read(d/stage/'before.json')['channel_group']['groups']['Orderer']['values']
        assert v['BatchSize']['value']['max_message_count']==size and v['BatchTimeout']['value']['timeout']=='4s'
    starts=[int(f.read_text()) for f in d.glob('start-*.txt')]
    t=min(starts);end=t+30000
    assert len(starts)==10 and s['first_ms']==t
    tx=records(d/'transactions.csv')
    ids={x['txid'] for x in tx}
    assert len(ids)==len(tx)==s['sent'] and seen.isdisjoint(ids)
    seen.update(ids)
    blocks=records(d/'blocks.csv')
    assert len(blocks)==post['height']-pre['height'] and all(0<int(x['total'])<=size for x in blocks)
    assert sum(int(x['total']) for x in blocks)==len(tx)
    assert all(x['contract']=='fedchain' and x['function']=='UpdateLocalModel' for x in tx)
    inside=[x for x in tx if t<=int(x['commit_ms'])<end]
    late=sum(int(x['commit_ms'])>=end for x in tx)
    assert len(inside)+late==len(tx)
    sent=sum(t<=int(x['sent_ms'])<end for x in tx)
    valid=sum(x['validation']=='VALID' for x in inside)
    delays=[int(x['end_ms'])-int(x['sent_ms']) for x in tx if x['status'] not in ('TIMEOUT','ERROR')]
    latency=statistics.mean(delays)/1000
    assert abs(latency-s['mean_confirmation_s'])<1e-9
    stats=records(d/'seconds.csv')
    window=[x for x in stats if 0<=int(x['second'])<30]
    assert sum(int(x['committed']) for x in window)==len(inside)
    assert sum(int(x['sent']) for x in window)==sent
    with (d/'caliper.log').open(encoding='utf8',errors='replace') as f:
        line=[l for l in f if l.startswith('| upload')][-1]
    success,fail,rate,maximum,minimum,avg,throughput=map(float,line.strip().strip('|').split('|')[1:])
    assert success+fail==len(tx)
    codes=collections.Counter(x['validation'] for x in tx)
    assert codes==s['validation']
    mvcc=codes['MVCC_READ_CONFLICT'];ep=codes['ENDORSEMENT_POLICY_FAILURE']
    flags=[]
    if ep:flags.append('endorsement_policy_failure')
    if abs(sent/30-target)>target*.05:flags.append('actual_rate_deviation_over_5pct')
    if s['timeout'] or len(delays)<len(tx):flags.append('coverage')
    if success!=codes['VALID']:flags.append('client_ledger_difference')
    if flags:issues.append(dict(case=key,flags='|'.join(flags),endorsement_fail=ep))
    rows.append(dict(order=int(r['order']),case=key,repeat=repeat,attempt=d.name,size=size,target_tps=target,
        start_ms=t,worker_start_spread_ms=max(starts)-t,sent_window=sent,actual_tps=sent/30,sent_total=len(tx),sent_after=len(tx)-sent,
        committed_window=len(inside),total_block_tps=len(inside)/30,committed_after=late,confirmed=len(delays),latency_s=latency,
        drain_after_window_s=max(0,s['last_end_ms']-end)/1000,drain_after_last_send_s=(s['last_end_ms']-s['last_send_ms'])/1000,
        coverage=len(delays)/len(tx),timeouts=s['timeout'],timeout_ratio=s['timeout']/len(tx),timeout_in_block=sum(x['status']=='TIMEOUT' for x in tx),
        uncommitted=s['sent']-len(tx),pending=s['pending'],valid_total=codes['VALID'],valid_window_tps=valid/30,mvcc=mvcc,mvcc_ratio=mvcc/len(tx),endorsement_fail=ep,
        caliper_success=int(success),caliper_fail=int(fail),caliper_send_tps=rate,caliper_total_tps=throughput,caliper_success_latency_s=avg,
        height_start=pre['height'],height_end=post['height'],growth=len(blocks),config_blocks=changed,peak_pending=max(int(x['pending']) for x in stats),
        cpu_mean_pct=statistics.mean(float(x['host_cpu_pct']) for x in window),used_ram_mean_gib=statistics.mean(int(x['used_bytes']) for x in window)/2**30,
        min_available_mib=min(int(x['ram_bytes'])-int(x['used_bytes']) for x in stats)/2**20,flags='|'.join(flags)))
if rows:
    export(b/'tables/trials.csv',rows)
    export(b/'tables/paper_comparison.csv',[{k:v for k,v in r.items() if k in ('case','size','target_tps','actual_tps','total_block_tps','latency_s') or k.startswith('caliper_')} for r in rows])
    if issues:export(b/'tables/anomalies.csv',issues)
    print(len(rows),len(seen),last['height'],len(issues),min(r['min_available_mib'] for r in rows))
    print({k:sum(x[k] for x in rows) for k in ['sent_total','committed_window','committed_after','valid_total','mvcc','endorsement_fail','timeouts','pending','growth','config_blocks']})
