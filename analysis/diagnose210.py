from pathlib import Path
import json,re,collections,csv,sys
b=Path('results/03_adaptive/strategy_1/v001/static_load/batch_003')
p=b/'raw/repeat_01/bs010_tps210/attempt_01'
d=p/'ledger'
def load(f):return json.loads(f.read_text(encoding='utf8'))
def table(name,rows):
    with (b/'tables'/name).open('w',newline='',encoding='utf8') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
start=min(int(f.read_text()) for f in d.glob('start-*'))
log=(p/'caliper/caliper.log').read_text(encoding='utf8',errors='replace').splitlines()
fatal={log[i+4].split()[4]:i+1 for i,line in enumerate(log) if line.startswith('node:internal/process/promises')}
sent={};done={};workers=[]
for f in d.glob('tx-*'):
    times=[];ids=[]
    for x in map(json.loads,f.read_text().splitlines()):
        if len(x)==4:
            sent[x[0]]=x[1];times.append(x[1]);ids.append(x[0])
        else:done[x[0]]=x[1:3]
    fail=next((i for i in ids if i in fatal),'')
    workers.append(dict(pid=f.stem[3:],sent=len(times),last_s=(max(times)-start)/1000,fatal_tx=fail,log_line=fatal.get(fail)))
table('workers.csv',workers)
print(workers,len(sent),len(done),sum(start<=t<start+60000 for t in sent.values()),collections.Counter(x[1] for x in done.values()))
if not (d/'ledger.json').exists():sys.exit()
chain={x[1]:x for x in load(d/'ledger.json')}
missing=sent.keys()-chain.keys()
print('chain',len(chain),'unmatched',len(missing),'unknown',len(chain.keys()-sent.keys()),'fatal',[(chain[i][0],chain[i][2]) for i in fatal])
assert chain.keys()<=sent.keys()
table('reconciliation.csv',[dict(txid=k,send_ms=v,block=chain[k][0] if k in chain else None,validation=chain[k][2] if k in chain else None,client=done.get(k),error_line=fatal.get(k)) for k,v in sent.items()])
dec=list(map(json.loads,(p/'controller/decisions.jsonl').read_text().splitlines()))
table('decisions.csv',dec)
print('decisions',len(dec),set(x['output'] for x in dec),max(x['current_tps'] for x in dec))
print('free',min((int(r['ram_bytes'])-int(r['used_bytes']))/2**20 for r in csv.DictReader((d/'resources.csv').open())))
prev=load(b.parent/'batch_002/checkpoint.json')['rows'][0]
fixed=load(b/'config_snapshot/summary.json')
keys='target actual sent_in sent_all committed total ratio all_delay send_s drain_s coverage status'.split()
table('comparison.csv',[dict(source=name,**{k:v.get(k) for k in keys}) for name,v in [('fixed10_first',fixed),('batch_002',prev),('batch_003',dict(target=210,actual=3909/60,sent_in=3909,sent_all=len(sent),committed=len(chain),send_s=60,coverage=len(done)/len(sent),status='INTERRUPTED'))]])
import os
sys.path.insert(0,str(Path('runtime/plot-deps').resolve()))
os.environ['MPLCONFIGDIR']=str(Path('runtime/plot-cache').resolve())
import matplotlib as mpl
mpl.use('Agg')
from matplotlib import pyplot as plt,font_manager
mpl.rcParams.update({'font.family':font_manager.FontProperties(fname='C:/Windows/Fonts/msyh.ttc').get_name(),'axes.unicode_minus':False})
fig,axes=plt.subplots(2,2,figsize=(12,7),layout='constrained')
for ax in axes.flat:
    ax.spines[['top','right']].set_visible(False)
    ax.grid(axis='y',alpha=.17);ax.set_axisbelow(True)
for ax,key,title in zip(axes[0],['total','all_delay'],['全程吞吐量（TPS）','确认均延迟（秒）']):
    bars=ax.bar(['固定容量 10','算法 1'],[fixed[key],prev[key]],width=.5,color=['#215885','#008470'])
    ax.bar_label(bars,fmt='%.3f');ax.margins(y=.2);ax.set_title('200 TPS  |  '+title)
ax=axes[1,0]
counts=collections.Counter((t-start)//1000 for t in sent.values())
ax.plot(range(60),[counts[i] for i in range(60)],color='#215885',label='每秒发送记录')
ax.axhline(210,ls='--',color='#bc471d',label='目标 210 TPS')
ax.set(title='探索档  |  实际输入未达标',xlabel='发送时间（秒）',ylabel='笔 / 秒',ylim=(0,245));ax.legend()
ax=axes[1,1]
y=sorted([x['sent'] for x in workers],reverse=True)
ax.bar_label(ax.bar(range(1,11),y,color=['#008470']*3+['#bc471d']*7))
ax.set(title='探索档  |  7 个进程提前退出',xlabel='工作进程（按发送量排序）',ylabel='发送记录（笔）',xticks=range(1,11),ylim=(0,1500))
fig.suptitle('算法 1 v001    /    同负载表现与 210 TPS 探索异常',fontsize=16)
fig.savefig(b/'figures/comparison.png',dpi=175)
