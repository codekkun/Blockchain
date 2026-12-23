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

import json,shutil
s=root/'results/02_saturation/search_001'
a=json.loads((s/'checkpoint.json').read_text(encoding='utf8'))
assert a['status'] in ['NOT_FOUND','WAITING_FOR_APPROVAL','INTERRUPTED']
c=s/'01_coarse'
out=c/'summary'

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
out=c/'summary'
archive=out/'interrupted_cpu050_batch001'
if not archive.exists():shutil.copytree(out,archive,ignore=shutil.ignore_patterns('interrupted_cpu050_batch001'))
t=b/'tables';t.mkdir(exist_ok=True)
with (t/'reconciliation.csv').open('w',newline='') as f:
    w=csv.writer(f);w.writerow(['id','sent_ms','client','commit_ms','validation'])
    for k,z in sent.items():w.writerow([k,z,done[k][2] if k in done else 'missing',*chain.get(k,('',''))])
def table(f,rr):
    with f.open('w',newline='') as stream:
        w=csv.DictWriter(stream,fieldnames=list(dict.fromkeys(k for r in rr for k in r)))
        w.writeheader();w.writerows(rr)
table(t/'windows.csv',rows)
warm=json.loads((b/'warmup/tps300/attempt_01/summary.json').read_text())
trials=[dict(kind='warmup',status='complete',target=300,actual=warm['actual'],total=warm['total'],delay_ms=warm['delay']*1000,coverage=warm['coverage']),dict(kind='raw',status='INTERRUPTED',target=300,coverage=17487/17577,**rows[-1])]
fig,axes=plt.subplots(1,3,figsize=(12,4),layout='constrained')
for ax,keys,title in zip(axes,[['actual','total'],['delay_ms'],['pending']],['实际输入与总进块 (TPS)','平均确认延迟 (ms)','窗末未完成 (笔)']):
    for k,label in zip(keys,['实际输入','总进块']):
        ax.plot(range(10,61,10),[r[k] for r in rows[:-1]],'o-',label=label)
    ax.axvspan(0,10,color='gray',alpha=.12)
    ax.set(title=title,xlabel='窗口结束时间（秒）')
    ax.grid(alpha=.2)
axes[0].legend()
fig.suptitle('0.5 核 · 300 TPS 中断轮诊断（灰色为前 10 秒，不用于饱和判定）')
for dest in [t,out]:
    table(dest/'trials.csv',trials)
    (dest/'trials.json').write_text(json.dumps(trials,indent=2))
    figs=(b if dest==t else out)/'figures'
    figs.mkdir(exist_ok=True)
    fig.savefig(figs/'diagnosis.png',dpi=160)
