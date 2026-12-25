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

import datetime as dt,re,json,collections
from pathlib import Path
def load(f):return json.loads(f.read_text(encoding='utf8'))
b=root/'results/03_adaptive/strategy_1/v001/static_load/batch_001'
d=b/'warmup/repeat_01/bs010_tps300/attempt_01';l=d/'ledger';c=d/'controller'
start=min(int(p.read_text()) for p in l.glob('start-*'))
sent={};done={};workers=[]
for p in l.glob('tx-*'):
    times=[]
    for x in map(json.loads,p.read_text().splitlines()):
        if len(x)==4:sent[x[0]]=x[1];times.append(x[1])
        else:done[x[0]]=x[1:3]
    workers.append(dict(process=p.stem,sent=len(times),last_s=(max(times)-start)/1000))
blocks={}
for line in (l/'peer.log').read_text(encoding='utf8').splitlines():
    if 'Committed block [' in line:
        blocks[int(line.split('Committed block [')[1].split(']')[0])]=round(dt.datetime.fromisoformat(line.split(' UTC')[0][-23:]+'+00:00').timestamp()*1000)
ledger=load(l/'ledger.json')
chain={x[1]:x for x in ledger}
assert len(chain)==len(ledger) and chain.keys()<=sent.keys()
size=lambda f:load(f)['channel_group']['groups']['Orderer']['values']['BatchSize']['value']['max_message_count']
change=load(c/'changes.json')[0];n=change['block']
assert set(blocks)-{x[0] for x in ledger}=={n} and size(l/'post/before.json')==size(c/'change_01/after.json')==50
assert load(l/'post/peer1.json')==load(l/'post/peer2.json')
count=collections.Counter(x[0] for x in ledger)
assert max(k for i,k in count.items() if i<n)<=10
def table(name,rows):
    with (b/'tables'/name).open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
table('workers.csv',workers)
table('transactions.csv',[dict(id=k,sent_ms=v,block=chain[k][0] if k in chain else None,client=done.get(k),validation=chain[k][2] if k in chain else None) for k,v in sent.items()])
table('blocks.csv',[dict(block=i,commit_ms=v,business=count[i],config=int(i==n)) for i,v in blocks.items()])
dec=list(map(json.loads,(c/'decisions.jsonl').read_text().splitlines()))
table('decisions.csv',dec)
change.update(commit_ms=blocks[n],effective_s=(blocks[n]-start)/1000,readback_cost_s=(change['readback']-change['begin'])/1000,commit_cost_s=(blocks[n]-change['begin'])/1000)
table('adjustments.csv',[change])
print(change,workers)
res=list(csv.DictReader((l/'resources.csv').open()))
cpu=list(csv.DictReader((d/'monitoring/cpu.csv').open()))
u,v=[min(cpu,key=lambda r:abs(int(r['epoch_ms'])-start-offset)) for offset in (0,30000)]
def diff(k):return int(v[k])-int(u[k])
rr=dict(kind='warmup',target=300,actual=sum(start<=x<start+30000 for x in sent.values())/30,sent=len(sent),matched=len(chain),unresolved=len(sent)-len(chain),confirmed=sum(x[1] not in ('ERROR','TIMEOUT') for x in done.values()),full_tps=None,ratio=None,decisions=len(dec),after_max=max(k for i,k in count.items() if i>n),full50=sum(k==50 for k in count.values()),cores=diff('usage_usec')/diff('epoch_ms')/1000,periods=diff('nr_periods'),throttled=diff('nr_throttled'),min_free=min((int(r['ram_bytes'])-int(r['used_bytes']))/2**20 for r in res))
print(rr,collections.Counter(x[1] for x in done.values()))
table('trials.csv',[rr])
(b/'tables/summary.json').write_text(json.dumps(rr,indent=2))
fig,axes=plt.subplots(1,2,figsize=(12,4),layout='constrained')
x=[(blocks[i]-start)/1000 for i in sorted(count)]
axes[0].scatter(x,[count[i] for i in sorted(count)],s=14,color='#00796b')
axes[0].axvline(change['effective_s'],color='#ba5222',ls='--',label='配置块 9642')
axes[0].legend();axes[0].set(xlabel='距预热起点（秒）',ylabel='实际业务笔数 / 块',title='真实链上调容 · 10 → 50')
y=sorted([r['sent'] for r in workers],reverse=True)
axes[1].bar_label(axes[1].bar(range(1,11),y,color=['#176497' if z==901 else '#ba5222' for z in y]))
axes[1].set(xticks=range(1,11),ylim=(0,1050),xlabel='工作进程（按发送数降序）',ylabel='发送记录（笔）',title='仅 4 个进程持续发送')
fig.suptitle('算法 1 v001 · 独立预热诊断，未计入正式评测')
fig.savefig(b/'figures/warmup.png',dpi=180)
