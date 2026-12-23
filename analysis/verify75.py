import json,csv,statistics,sys,hashlib,collections,datetime
from pathlib import Path
root=Path(__file__).resolve().parents[1]
def read(p):return json.loads(p.read_text(encoding='utf8'))
def records(p):
    with p.open(encoding='utf-8-sig') as f:return list(csv.DictReader(f))
def export(p,rows):
    with p.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]))
        w.writeheader();w.writerows(rows)

import itertools,random
base=root/'results/01_figure7'
out=base/'summary_001'
tab=out/'tables'
if not __debug__:raise RuntimeError('assertions required')
seen=set();allrows=[];sources=[]
for i in range(1,4):
    batch=f'batch_{i:03}'
    repeat=f'repeat_{i:02}'
    b=base/batch
    checkpoint=read(b/'checkpoint.json')
    plan=records(b/'plan.csv')
    assert checkpoint['done']==[r['case'] for r in plan[:len(checkpoint['done'])]]
    assert checkpoint["status"]=="complete" and len(plan)==25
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
        index={x[1]:x for x in read(d/'ledger.json')}
        sends={}; ends={}
        for f in d.glob('tx-*.jsonl'):
            for line in f.read_text().splitlines():
                event=json.loads(line)
                dest=sends if len(event)==4 else ends
                assert event[0] not in dest
                dest[event[0]]=event[1:]
        assert sends.keys()==ends.keys()==index.keys()==ids
        stamps={int(z['block']):int(z['commit_ms']) for z in blocks}
        for x in tx:
            uid=x['txid'];n=int(x['block'])
            assert index[uid]==[n,uid,x['validation'],'fedchain','UpdateLocalModel',x['org'],x['hash'],int(x['response'])]
            assert int(x['commit_ms'])==stamps[n] and sends[uid]==[int(x['sent_ms']),x['org'],int(x['hash'])]
            assert ends[uid][:2]==[int(x['end_ms']),x['validation']] and x['status']==x['validation']
        assert len(ids)==len(delays)==s['confirmed'] and s['pending']==s['timeout']==0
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

    m=read(b/'manifest.json')
    assert last==checkpoint['expected'] and m['status']=='complete'
    expected=list(itertools.product(range(10,51,10),range(50,251,50)))
    random.Random(71100+i).shuffle(expected)
    assert expected==[(r['size'],r['target_tps']) for r in rows]
    original=records(b/'tables/trials.csv')
    assert len(original)==25
    for old,new in zip(original,rows):
        assert all(old[k]==str(v) for k,v in new.items()),new['case']
        new['batch']=batch
        new['kind_state']='unknown' if i<3 else records(b/'tables/environment.csv')[new['order']-1]['kind_state']
    sources.append(dict(batch=batch,path=b.relative_to(root).as_posix(),seed=m['seed'],sha256={k:hashlib.sha256((b/k).read_bytes()).hexdigest() for k in ['plan.csv','manifest.json','checkpoint.json','tables/trials.csv']},end=last))
    allrows.extend(rows)
    print(batch,len(rows),len(seen),flush=True)
tab.mkdir(parents=True,exist_ok=True)
export(tab/'trials.csv',allrows)
export(tab/'anomalies.csv',[r for r in allrows if r['flags'] or r['kind_state']=='stopped_during_window'])
(out/'source_batches.json').write_text(json.dumps(sources,indent=2))
summary=[]
for target,size in itertools.product(range(50,251,50),range(10,51,10)):
    group=[r for r in allrows if r['size']==size and r['target_tps']==target]
    assert len(group)==3
    a=dict(target_tps=target,size=size,n=3)
    for k in 'total_block_tps latency_s caliper_total_tps caliper_success_latency_s actual_tps committed_after coverage mvcc_ratio valid_window_tps cpu_mean_pct used_ram_mean_gib endorsement_fail'.split():
        v=[r[k] for r in group]
        for suffix,val in zip(['r1','r2','r3','mean','sd','min','max'],[*v,statistics.mean(v),statistics.stdev(v),min(v),max(v)]):a[k+'_'+suffix]=val
    summary.append(a)
export(tab/'summary.csv',summary)
export(tab/'paper_comparison.csv',[{k:v for k,v in r.items() if k in ('target_tps','size','batch','actual_tps','total_block_tps','latency_s') or k.startswith('caliper_')} for r in allrows])
