import csv,json,sys,re,datetime as dt,collections,statistics
from pathlib import Path
d=Path(sys.argv[1])
def read(n):return json.loads((d/n).read_text())
def table(name,fields,rows):
    with (d/name).open('w',newline='') as f:
        w=csv.writer(f);w.writerow(fields.split());w.writerows(rows)
sent={};done={};cost=[]
for f in d.glob('tx-*.jsonl'):
    for line in f.read_text().splitlines():
        x=json.loads(line)
        dst=sent if len(x)==4 else done
        assert x[0] not in dst
        dst[x[0]]=x[1:]
        if dst is done:cost.append(x[4])
memory=(d/'memory.json').exists() or (d/'client_exit.json').exists()
assert sent and done.keys()<=sent.keys() and (memory or sent.keys()==done.keys())
blocks={}
for line in (d/'peer.log').open(encoding='utf8',errors='replace'):
    m=re.search(r'(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d+) UTC .*?\[mychannel\] Committed block \[(\d+)\] with (\d+) transaction',line)
    if m:
        t,n,k=m.groups()
        blocks[int(n)]=(round(dt.datetime.fromisoformat(t+'+00:00').timestamp()*1000),int(k))
first=read('pre/peer1.json')['height'];end=read('post/peer1.json')['height']
assert set(blocks)==set(range(first,end))
changes=list((d.parent/'controller').glob('change_*/config_block'))
for path in changes:
    n=int(path.read_text())
    assert blocks[n][1]==1
    blocks.pop(n)
table('blocks.csv','block commit_ms total',[(n,*v) for n,v in blocks.items()])
ledger=read('ledger.json')
byid={r[1]:r for r in ledger if r[1] in sent and r[3:5]==['fedchain','UpdateLocalModel']}
assert len(byid)==len(sent)==len(ledger)
assert collections.Counter(x[0] for x in byid.values())=={n:b[1] for n,b in blocks.items()}
starts=[int(f.read_text()) for f in d.glob('start-*.txt')]
if starts: assert len(starts)==10
start=min(starts) if starts else min(x[0] for x in sent.values())
times=collections.defaultdict(collections.Counter)
def at(t):return times[(t-start)//1000]
counts=collections.Counter()
rows=[];confirmed=[];proof=None
post=read('post/org1-peer1.json')
for tx,(s,org,h) in sent.items():
    e,status,*_=done.get(tx,(None,"MISSING"))
    n,_,code,cc,fn,o,key,response=byid[tx]
    assert (org,str(h))==(o,key)
    commit=blocks[n][0]
    at(s)['sent']+=1;at(commit)['committed']+=1
    counts[code]+=1
    if e is not None:at(e)['complete']+=1
    if status=='TIMEOUT':at(e)['timeout']+=1
    elif status not in ('ERROR','MISSING'):
        assert code==status
        at(e)['confirmed']+=1;at(e)['delay_ms']+=e-s;confirmed.append(e-s)
    if code=='VALID':
        at(commit)['valid']+=1
        if org=='org1' and key==post['curHashId'] and response==200:
            proof=dict(id=tx,block=n,org=org,key=key,response=response,validation=code)
    elif code=='MVCC_READ_CONFLICT':at(commit)['mvcc']+=1
    rows.append([tx,s,e,status,n,commit,code,cc,fn,org,h,response])
if not starts:assert proof and post['curHashId']!=read('pre/org1-peer1.json')['curHashId']
table('transactions.csv','txid sent_ms end_ms status block commit_ms validation contract function org hash response',rows)
pending=0;output=[]
with (d/'resources.csv').open() as f: resources=list(csv.DictReader(f))
for i in range(min(0,min(times)),max(times)+1):
    r=times[i];pending+=r['sent']-r['complete']
    t=start+i*1000
    sample=min(resources,key=lambda x:abs(int(x['epoch_ms'])-t-500))
    output.append([i,t,r['sent'],r['complete'],pending,r['timeout'],r['committed'],r['valid'],r['mvcc'],r['confirmed'],r['delay_ms']/r['confirmed']/1000 if r['confirmed'] else '',*sample.values()])
table('seconds.csv','second start_ms sent complete pending timeout committed valid mvcc confirmed latency_s '+' '.join(resources[0]),output)
assert pending==len(sent)-len(done)
summary=dict(sent=len(sent),completed=len(done),pending=pending,confirmed=len(confirmed),timeout=sum(v['timeout'] for v in times.values()),validation=counts,blocks=len(blocks),proof=proof,first_ms=start,last_send_ms=max(x[0] for x in sent.values()),last_end_ms=max((x[0] for x in done.values()),default=None),mean_confirmation_s=statistics.mean(confirmed)/1000 if confirmed else None,send_hook_ms=sum(cost),send_hook_p99_ms=statistics.quantiles(cost,n=100)[98] if len(cost)>1 else None,resource_sample_max_ms=max(float(x['collector_ms']) for x in resources),max_lag_ms=max(float(x['lag_ms']) for x in resources),collector_cpu_s=resources[-1]['process_cpu_s'])
print(summary)
(d/'summary.json').write_text(json.dumps(summary,indent=2))
if starts: sys.exit(0)
ck=read('checkpoint.json');ck['status']='audited';(d/'checkpoint.json').write_text(json.dumps(ck,indent=2))
