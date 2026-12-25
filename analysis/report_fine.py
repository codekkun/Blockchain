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

import json
s=root/'results/02_saturation/search_003'
a=json.loads((s/'checkpoint.json').read_text(encoding='utf8'))
assert a['stage']=='9B' and a['status']=='COMPLETED'
b=s/'02_fine/batch_001'
out=b/'tables';out.mkdir(exist_ok=True)
def table(f,rows):
    with f.open('w',newline='',encoding='utf-8-sig') as stream:
        w=csv.DictWriter(stream,fieldnames=list(dict.fromkeys(k for r in rows for k in r)))
        w.writeheader();w.writerows(rows)

rows=a['fine']
for i,r in enumerate(rows,1):
    r['order']=i
    d=s/r['path'];l=d/'ledger'
    ids={x[0] for f in l.glob('tx-*') for x in map(json.loads,f.read_text().splitlines()) if len(x)==4}
    blocks={int(x['block']):int(x['commit_ms']) for x in csv.DictReader((l/'blocks.csv').open())}
    stamps={x[1]:blocks[x[0]] for x in json.loads((l/'ledger.json').read_text())}
    start=min(int(f.read_text()) for f in l.glob('start-*'))
    assert ids==stamps.keys() and abs(len(ids)*1000/(max(stamps.values())-start)-r['total'])<1e-7
    assert all(x['quota_us']=='15000' and x['cpu']=='2' for x in csv.DictReader((d/'monitoring/cpu.csv').open()))
table(out/'fine_trials.csv',rows)
g=sorted(rows+[z for z in a['completed'] if z['kind']=='raw'],key=lambda z:z['target'])
table(out/'summary.csv',g)
summary=dict(confirmed=a['confirmed_interval'],low=a['low'],high=a['high'],fine=rows,peak=max(g,key=lambda r:r['total'])['target'])
(out/'fine_summary.json').write_text(json.dumps(summary,indent=2))
fig,axes=plt.subplots(1,3,figsize=(13,4),layout='constrained')
for ax,k,title in zip(axes,['total','ratio','delay'],['全程总进块 (TPS)','吞吐达成率 (%)','已确认样本平均延迟 (秒)']):
    for kind,label,color in [('raw','粗搜 60 秒','#386792'),('fine','细搜 30 秒','#c75d24')]:
        group=[r for r in g if r['kind']==kind]
        ax.plot([r['actual'] for r in group],[r[k]*(100 if k=='ratio' else 1) if r[k]!=None else None for r in group],'o-',color=color,label=label)
    if a['confirmed_interval']:ax.axvspan(a['low'],a['high'],color='#007e73',alpha=.13)
    if k=='ratio':ax.axhline(95,ls='--',color='grey')
    ax.grid(alpha=.2);ax.set(title=title,xlabel='实际输入 TPS')
axes[0].legend()
fig.suptitle('容量 10 笔 · Orderer 0.15 核 · 第 9B 步')
(b/'figures').mkdir(exist_ok=True)
fig.savefig(b/'figures/fine.png',dpi=170)
for r in rows:print(*(r[k] for k in 'target actual sent_all committed seconds drain_s total ratio steady delay all_delay coverage timeout confirmed peak pending_series cores throttled periods throttle_s min_free_mib label'.split()))
