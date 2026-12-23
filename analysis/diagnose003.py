from pathlib import Path
import csv,json,statistics
s=Path('results/02_saturation/search_003')

import re,datetime as dt
d=s/'01_coarse/cpu_015/batch_001/warmup/tps300/attempt_01'
l=d/'ledger';b=d.parents[2]
x=[json.loads(line) for f in l.glob('tx-*.jsonl') for line in f.read_text().splitlines()]
sent={r[0]:r[1] for r in x if len(r)==4}
done={r[0]:r for r in x if len(r)>4}
cpu=list(csv.DictReader((d/'monitoring/cpu.csv').open()))
res=list(csv.DictReader((l/'resources.csv').open()))
start=min(int(f.read_text()) for f in l.glob('start-*'))
blocks={}
for line in (l/'peer-recovery.log').read_text(encoding='utf8').splitlines():
    if 'Committed block [' in line:
        blocks[int(line.split('Committed block [')[1].split(']')[0])]=round(dt.datetime.fromisoformat(line.split(' UTC')[0][-23:]+'+00:00').timestamp()*1000)
assert set(blocks)==set(range(7,908))
chain={t[1]:(blocks[t[0]],t[2]) for t in json.loads((l/'ledger.json').read_text())}
assert chain.keys()==sent.keys() and len(chain)==9010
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

print(rows[-1])
assert json.loads((l/'post/peer1.json').read_text())==json.loads(Path('artifacts/debug/post003a/peer2.json').read_text())
out=s/'01_coarse/summary'
def write(p,data):
    with p.open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(data[0]))
        w.writeheader();w.writerows(data)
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

last=max(blocks.values())
span=(last-start)/1000
n=sum(start<=z<start+30000 for z in sent.values())
lag=[v[1]-sent[k] for k,v in done.items() if v[2] not in ('TIMEOUT','ERROR')]
peak=count=0
for t,delta in sorted([(v,1) for v in sent.values()]+[(v[1],-1) for v in done.values()]):
    count+=delta;peak=max(peak,count)
free=[(int(z['ram_bytes'])-int(z['used_bytes']))/2**20 for z in res]
trial=dict(status='INTERRUPTED',kind='warmup',target=300,send_s=30,sent=len(sent),in_window=n,tail=len(sent)-n,actual=n/30,committed=len(chain),start_ms=start,last_send_ms=max(sent.values()),last_commit_ms=last,elapsed=span,drain_s=span-30,total=len(chain)/span,ratio=len(chain)/span/(n/30),steady=rows[-1]['total'],peak=peak,received=len(lag),coverage=len(lag)/len(sent),delay_ms=statistics.mean(lag),timeout=sum(z[2]=='TIMEOUT' for z in done.values()),min_free=min(free),unresolved=len(sent)-len(done))
print(trial,rows[-2])
fig,axes=plt.subplots(1,2,figsize=(10,4),layout='constrained')
for line,name in [(sent.values(),'累计发送'),([v[0] for v in chain.values()],'累计进块')]:
    axes[0].plot([(v-start)/1000 for v in sorted(line)],range(1,len(sent)+1),label=name)
axes[0].axvline(30,ls=':',color='grey');axes[0].legend();axes[0].set(xlabel='秒',ylabel='笔')
axes[1].plot([(int(z['epoch_ms'])-start)/1000 for z in res],free)
axes[1].axhline(250,ls='--',color='#b24119',label='保护线 250 MiB')
axes[1].set(xlabel='秒',ylabel='主机可用内存 (MiB)');axes[1].legend()
fig.suptitle('0.15 核预热现场 · 停止发压后按 Peer 提交记录补核')
for folder in [b,out]:
    p=folder/'tables' if folder==b else folder
    p.mkdir(parents=True,exist_ok=True)
    write(p/'windows.csv',rows)
    write(p/'trials.csv',[trial])
    (p/'trials.json').write_text(json.dumps([trial],indent=2))
    (folder/'figures').mkdir(exist_ok=True)
    fig.savefig(folder/'figures/warmup.png',dpi=165)
with (b/'tables/reconciliation.csv').open('w',newline='') as f:
    w=csv.writer(f);w.writerow(['id','sent_ms','commit_ms','validation','client'])
    for k,z in sent.items():w.writerow([k,z,*chain[k],done[k][2] if k in done else 'missing'])
