"""Read-only audit of raw measurements, write derived formal tables and figures."""
from pathlib import Path
import sys,os,json,csv,statistics
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/'runtime/plot-deps'))
os.environ['MPLCONFIGDIR']=str(root/'runtime/plot-cache')
import matplotlib as mpl
mpl.use('Agg')
from matplotlib import pyplot as plt,font_manager
mpl.rcParams.update({'font.family':font_manager.FontProperties(fname='C:/Windows/Fonts/msyh.ttc').get_name(),'axes.unicode_minus':False,'font.size':11})
def load(f):return json.loads(f.read_text(encoding='utf8'))
def read(f):
    with f.open(encoding='utf8') as stream:return list(csv.DictReader(stream))
base=root/'results/03_adaptive/strategy_1/v001/static_load'
explore=sys.argv[1:]==['--explore-210']
prior=base/'batch_002'
b=base/'batch_004' if explore else prior
a=load(b/'checkpoint.json')
rows=a['rows']
if explore:
    from hashlib import sha256
    old_ck=prior/'checkpoint.json'
    assert sha256(old_ck.read_bytes()).hexdigest()==a['source']['checkpoint_sha256']
    rows=load(old_ck)['rows']+rows
    assert [r['target'] for r in rows]==[200,210]
    assert sha256((prior/rows[0]['path']/'summary.json').read_bytes()).hexdigest()==a['source']['summary_sha256']
baseline=load(b/'config_snapshot/summary.json')
assert rows and a['status'] in ('COMPLETED','INVALID','INTERRUPTED')
def table(name,data):
    if not data:return
    with (b/'tables'/name).open('w',newline='',encoding='utf-8-sig') as f:
        w=csv.DictWriter(f,fieldnames=list(data[0]));w.writeheader();w.writerows(data)
old={x['id'] for x in read(base/'batch_001/tables/transactions.csv')}
if explore:old.update(x['txid'] for x in read(base/'batch_003/tables/reconciliation.csv'))
dec=[];changes=[];perf=[];workers=[]
for m in rows:
    t=m['target'];p=(prior if t==200 else b)/m['path'];d=p/'ledger'
    tx=read(d/'transactions.csv');blocks=read(d/'blocks.csv')
    ids={x['txid'] for x in tx}
    assert len(ids)==m['committed']==m['sent_all'] and ids.isdisjoint(old)
    old.update(ids)
    start=min(int(x.read_text()) for x in d.glob('start-*'))
    elapsed=max(int(x['commit_ms']) for x in tx)-start
    assert abs(len(ids)*1000/elapsed-m['total'])<1e-8
    assert sum(int(x['total']) for x in blocks)==len(ids)
    assert load(d/'post/peer1.json')==load(d/'post/peer2.json')
    for f in d.glob('tx-*'):
        times=[x[1] for x in map(json.loads,f.read_text().splitlines()) if len(x)==4]
        workers.append(dict(target=t,worker=f.stem,sent=len(times),last_s=(max(times)-start)/1000))
    dec.extend(dict(target=t,**json.loads(line)) for line in (p/'controller/decisions.jsonl').read_text().splitlines())
    for i,z in enumerate(m['changes'],1):
        cfg=load(p/f'controller/change_{i:02}/after.json')
        assert cfg['channel_group']['groups']['Orderer']['values']['BatchSize']['value']['max_message_count']==z['new']
        assert all(int(x['block'])!=z['block'] for x in blocks)
        changes.append(dict(target=t,**z,effective_s=(z['commit']-start)/1000,commit_s=(z['commit']-z['begin'])/1000,readback_s=z['cost_ms']/1000))
    perf.append(dict(**{k:v for k,v in m.items() if k not in ('changes','memory')},adjustments=len(m['changes']),full50=sum(int(x['total'])==50 for x in blocks)))
table('performance.csv',perf);table('decisions.csv',dec);table('block_changes.csv',changes);table('workers.csv',workers)

keys='target actual sent_in tail committed send_s drain_s seconds total ratio all_delay coverage status peak backlog steady cores throttled periods min_free_mib'.split()
table('comparison.csv',[dict(source=name,**{k:v.get(k) for k in keys}) for name,v in zip(['fixed10_first','batch_002','batch_004'],[baseline,*rows])])
fig,axs=plt.subplots(2,2,figsize=(12,7.3),layout='constrained')
blue='#165887';green='#008673';orange='#b54b20'
for ax in axs.flat:
    ax.spines[['top','right']].set_visible(False)
    ax.grid(axis='y',alpha=.18);ax.set_axisbelow(True)
for ax,key,title in zip(axs[0],['total','all_delay'],['全程总进块吞吐量（TPS）','平均确认延迟（秒）']):
    bars=ax.bar(['固定 10 笔','算法 1'],[baseline[key],rows[0][key]],color=[blue,green],width=.55)
    ax.bar_label(bars,fmt='%.3f',padding=3)
    ax.margins(y=.20);ax.set_title('200 TPS   |   '+title,loc='left')
x=[m['target'] for m in rows]
ax=axs[1,0]
ax.axhline(95,color=orange,ls='--',label='判定线 95%')
ax.plot(x,[m['ratio']*100 for m in rows],'o-',color=green)
for t,m in zip(x,rows):ax.annotate(f"{m['ratio']:.2%}",(t,m['ratio']*100),xytext=(0,7),textcoords='offset points',ha='center')
ax.set_xlim(195,max(x)+5);ax.set(xticks=x,xlabel='目标输入（TPS）',ylabel='达成率（%）')
ax.set_title('算法 1   |   逐档达成率',loc='left');ax.margins(.15,.35);ax.set_ylim(min(90,min(m['ratio']*100 for m in rows)-3),104);ax.legend(loc='upper center')
ax=axs[1,1]
z=read(b/rows[-1]['path']/'ledger/blocks.csv')
ax.scatter([(int(v['commit_ms'])-rows[-1]['start_ms'])/1000 for v in z],[int(v['total']) for v in z],s=9,color=blue)
for v in changes:
    if v['target']==x[-1]:ax.axvline(v['effective_s'],color=orange,ls='--',label=f"配置块 {v['block']}")
ax.set(xlabel='距本轮起点（秒）',ylabel='业务交易数（笔）',ylim=(0,60))
ax.set_title(f'{x[-1]} TPS   |   实际区块填充',loc='left')
if changes:ax.legend(loc='lower right')
fig.suptitle('FedChain    /    算法 1 v001     ·     Orderer 0.15 核，首次固定基线对照',fontsize=16)
fig.savefig(b/'figures/formal.png',dpi=190)

print(len(dec),perf[0]['full50'],len(workers),[(k,rows[0][k]-baseline[k],rows[0][k]/baseline[k]-1) for k in ('all_delay','total')])
