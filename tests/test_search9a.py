import csv,json,datetime as dt
from pathlib import Path
from experiments.saturation_search.runner import point,decision,configs,next_action
from monitor.search_guard import protect
from analysis.search_metrics import whole
from experiments.saturation_search.state import ROOT
r=configs()['criteria']
for n in range(4):
    rows=[]
    for k,t in [('warmup',300),('raw',300),('raw',200),('raw',100)]:
        assert point(rows)[:2]==(k,t)
        rows.append(dict(kind=k,target=t,actual=t,total=t if t<=100*n else t/2,backlog=t>100*n,delay=1))
    assert not point(rows)
    assert decision(rows,r)==(100*n or None,100*(n+1) if n<3 else None)
    rows[1]['actual']=250
    assert decision(rows,r)==(None,None)
safe=dict(E_free_bytes=12*2**30,C_free_bytes=12*2**30,ram_bytes=2**30,used_bytes=0)
for i in range(300):
    protect([dict(safe,pending=10000,timeout=5000)]*5,True,i%60,120)
for samples,healthy,idle in [([dict(safe,used_bytes=2**30)]*5,True,1),([dict(safe,C_free_bytes=1)],True,1),([safe],False,1),([safe],True,120)]:
    try:protect(samples,healthy,idle,120)
    except RuntimeError:continue
    raise AssertionError()
d=ROOT/'results/02_saturation/search_002/01_coarse/cpu_015/batch_001/warmup/tps300/attempt_01/ledger'
start=min(int(f.read_text()) for f in d.glob('start-*'))
ledger=json.loads((d/'ledger.json').read_text())
blocks={}
for line in (d/'peer.log').open(encoding='utf8'):
    if 'Committed block [' in line:
        blocks[int(line.split('Committed block [')[1].split(']')[0])]=round(dt.datetime.fromisoformat(line.split(' UTC')[0][-23:]+'+00:00').timestamp()*1000)
last=max(blocks[x[0]] for x in ledger)
n=len({x[1] for x in ledger})
assert n==9010 and last-start==55309
print('offline passed',whole(start,last,n))

from analysis.search_metrics import duration
assert duration(60,1000,{'stop_ms':23345})==(22.345,'EARLY_STOP_MEMORY')
assert duration(60,1000,{'stop_ms':62000})==(60,'DRAIN_MEMORY')
assert duration(60,1000,None)==(60,'COMPLETE')
