from pathlib import Path
import csv,json,statistics
s=Path('results/02_saturation/search_003')

import re,datetime as dt
d=s/'02_fine/batch_001/raw/tps150/attempt_01'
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
assert set(blocks)==set(range(4511,4650))
chain={t[1]:(blocks[t[0]],t[2]) for t in json.loads((l/'ledger.json').read_text())}
assert done.keys()<=chain.keys()<=sent.keys()
rows=[]
for i,j in [(i,i+10) for i in range(0,30,10)]+[(0,30),(10,30)]:
    lo,hi=start+i*1000,start+j*1000
    n=sum(lo<=v<hi for v in sent.values())
    codes=[v for t,v in chain.values() if lo<=t<hi]
    lag=[r[1]-sent[k] for k,r in done.items() if lo<=r[1]<hi and r[2]!='TIMEOUT']
    p=sum(t<hi and (k not in done or done[k][1]>=hi) for k,t in sent.items())
    u,v=[min(cpu,key=lambda z:abs(int(z['epoch_ms'])-t)) for t in (lo,hi)]
    def delta(k):return int(v[k])-int(u[k])
    rows.append(dict(begin=i,end=j,actual=n/(j-i),total=len(codes)/(j-i),ratio=len(codes)/n,valid=codes.count('VALID')/(j-i),mvcc=codes.count('MVCC_READ_CONFLICT')/len(codes),samples=len(lag),delay_ms=statistics.mean(lag),pending=p,timeout=sum(lo<=r[1]<hi and r[2]=='TIMEOUT' for r in done.values()),cores=delta('usage_usec')/delta('epoch_ms')/1000,periods=delta('nr_periods'),throttled=delta('nr_throttled'),throttle_ms=delta('throttled_usec')/1000,free_mib=min((int(z['ram_bytes'])-int(z['used_bytes']))/2**20 for z in res if lo<=int(z['epoch_ms'])<hi)))

from pathlib import Path
import sys,os,csv,statistics
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/'runtime/plot-deps'))
os.environ['MPLCONFIGDIR']=str(root/'runtime/plot-cache')
import matplotlib as mpl
mpl.use('Agg')
from matplotlib import pyplot as plt,font_manager
font=font_manager.FontProperties(fname='C:/Windows/Fonts/msyh.ttc')
mpl.rcParams.update({'font.family':font.get_name(),'axes.unicode_minus':False,'font.size':11})

out=b/'tables';out.mkdir(exist_ok=True)
def write(name,rr):
    with (out/name).open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rr[0]))
        w.writeheader();w.writerows(rr)
for z in rows:
    z['observed_commit_rate']=z.pop('total');z.pop('ratio')
write('windows.csv',rows)
workers=[]
for f in l.glob('tx-*'):
    sends=[r[1] for r in map(json.loads,f.read_text().splitlines()) if len(r)==4]
    workers.append(dict(worker=f.stem,count=len(sends),last_ms=max(sends)-start))
write('workers.csv',workers)
write('transactions.csv',[dict(id=k,send_ms=v,client=done[k][2] if k in done else None,commit_ms=chain.get(k,[None])[0],validation=chain[k][1] if k in chain else None) for k,v in sent.items()])
lag=[v[1]-sent[k] for k,v in done.items()]
rr=dict(target=150,actual=rows[3]['actual'],sent=len(sent),inside=round(rows[3]['actual']*30),matched=len(chain),unresolved=len(sent)-len(chain),confirmed=len(done),delay_ms=statistics.mean(lag),last_observed_s=(max(blocks.values())-start)/1000,full_tps=None,ratio=None,status='INTERRUPTED',min_free=min((int(z['ram_bytes'])-int(z['used_bytes']))/2**20 for z in res))
print(rr,rows[3],workers)
write('trials.csv',[rr])
(out/'summary.json').write_text(json.dumps(rr,indent=2))
fig,ax=plt.subplots(figsize=(8,4),layout='constrained')
y=sorted([z['count'] for z in workers],reverse=True)
ax.bar_label(ax.bar(range(1,11),y,color=['#176497' if i>5 else '#bc5228' for i in y]))
ax.set(xticks=range(1,11),ylim=(0,510),xlabel='工作进程（按发送数降序）',ylabel='记录发送笔数',title='150 TPS 中点输入未达标 · 30 秒轮次，含尾部发送')
(b/'figures').mkdir(exist_ok=True)
fig.savefig(b/'figures/workers.png',dpi=165)
