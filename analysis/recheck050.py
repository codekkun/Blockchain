from pathlib import Path
import csv,json,statistics
s=Path('results/02_saturation/search_001')

import re,datetime as dt
d=s/'01_coarse/cpu_050/batch_002/raw/tps300/attempt_01'
l=d/'ledger';b=d.parents[2]
x=[json.loads(line) for f in l.glob('tx-*.jsonl') for line in f.read_text().splitlines()]
sent={r[0]:r[1] for r in x if len(r)==4}
done={r[0]:r for r in x if len(r)>4}
cpu=list(csv.DictReader((d/'monitoring/cpu.csv').open()))
res=list(csv.DictReader((l/'resources.csv').open()))
start=min(int(f.read_text()) for f in l.glob('start-*'))
blocks={}
for line in (l/'peer.log').read_text(encoding='utf8').splitlines():
    if 'Committed block [' in line:
        blocks[int(line.split('Committed block [')[1].split(']')[0])]=round(dt.datetime.fromisoformat(line.split(' UTC')[0][-23:]+'+00:00').timestamp()*1000)
assert set(blocks)==set(range(908,2666))
chain={t[1]:(blocks[t[0]],t[2]) for t in json.loads((l/'ledger.json').read_text())}
assert chain.keys()<=sent.keys()
rows=[]
for i,j in [(i,i+10) for i in range(0,60,10)]+[(10,60)]:
    lo,hi=start+i*1000,start+j*1000
    n=sum(lo<=v<hi for v in sent.values())
    codes=[v for t,v in chain.values() if lo<=t<hi]
    lag=[r[1]-sent[k] for k,r in done.items() if lo<=r[1]<hi and r[2]!='TIMEOUT']
    p=sum(t<hi and (k not in done or done[k][1]>=hi) for k,t in sent.items())
    u,v=[min(cpu,key=lambda z:abs(int(z['epoch_ms'])-t)) for t in (lo,hi)]
    def delta(k):return int(v[k])-int(u[k])
    rows.append(dict(begin=i,end=j,actual=n/(j-i),total=len(codes)/(j-i),ratio=len(codes)/n,valid=codes.count('VALID')/(j-i),mvcc=codes.count('MVCC_READ_CONFLICT')/len(codes),samples=len(lag),delay_ms=statistics.mean(lag),pending=p,timeout=sum(lo<=r[1]<hi and r[2]=='TIMEOUT' for r in done.values()),cores=delta('usage_usec')/delta('epoch_ms')/1000,periods=delta('nr_periods'),throttled=delta('nr_throttled'),throttle_ms=delta('throttled_usec')/1000,free_mib=min((int(z['ram_bytes'])-int(z['used_bytes']))/2**20 for z in res if lo<=int(z['epoch_ms'])<hi)))
print(rows[-1], [r['pending'] for r in rows[:-1]])
print('timeouts matched',sum(k in chain and r[2]=='TIMEOUT' for k,r in done.items()))
print('cpu last offset',int(cpu[-1]['epoch_ms'])-start)

assert len(sent)==17577 and len(chain)==17576 and len(done)==17567
assert len(x)==len(sent)+len(done) and rows[-1]['total']==291.4 and rows[-1]['actual']==291.34
assert all(r['quota_us']=='50000' and r['cpu']=='2' for r in cpu)
assert all(r[3:5]==['fedchain','UpdateLocalModel'] for r in json.loads((l/'ledger.json').read_text()))
assert all(json.loads((Path('artifacts/debug')/p/f'peer{i}.json').read_text())==json.loads((l/'post/peer1.json').read_text()) for p in ['pre025a','pre025b'] for i in [1,2])
cut=max(int(f.read_text()) for f in l.glob('start-*'))+60000
assert sum(r[2]=='TIMEOUT' and r[1]>=cut and k in chain and 'Event strategy not satisfied within the timeout period' in r[3] for k,r in done.items())==80
print('ledger and steady window verified')
