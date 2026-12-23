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
s=root/'results/02_saturation/search_002'
a=json.loads((s/'checkpoint.json').read_text(encoding='utf8'))
assert a['status'] in ['WAITING_FOR_APPROVAL','NOT_FOUND','INTERRUPTED']
c=s/'01_coarse';out=c/'summary';b=c/'cpu_015/batch_001'
def table(f,rows):
    with f.open('w',newline='',encoding='utf-8-sig') as stream:
        w=csv.DictWriter(stream,fieldnames=list(dict.fromkeys(k for r in rows for k in r)))
        w.writeheader();w.writerows(rows)
rows=a['completed']
for i,r in enumerate(rows,1):
    r.update(order=i,delay_ms=r['delay']*1000)
raw=[r for r in rows if r['kind']=='raw']
for dest in [out,b]:
    subset=[r for r in rows if dest==out or r['profile']=='cpu_015']
    t=dest if dest==out else dest/'tables'
    t.mkdir(exist_ok=True)
    if not subset:continue
    table(t/'trials.csv',subset)
    (t/'trials.json').write_text(json.dumps(subset,indent=2))
    formal=[r for r in subset if r['kind']=='raw']
    if not formal:continue
    if dest==out:
        history=json.loads((s.parent/'search_001/checkpoint.json').read_text(encoding='utf8'))['completed']
        formal=[dict(r,delay_ms=r['delay']*1000) for r in history if r['kind']=='raw']+formal
    table(t/('cpu_comparison.csv' if dest==out else 'summary.csv'),formal)
    fig,axes=plt.subplots(1,3,figsize=(12,4),layout='constrained')
    for ax,k,title in zip(axes,['total','delay_ms','pending'],['稳态总进块 (TPS)','平均确认延迟 (ms)','窗末待确认 (笔)']):
        for profile,label,color in [('cpu_050','0.5 核（复核）','#176497'),('cpu_025','0.25 核','#bf5724'),('cpu_015','0.15 核','#048568')]:
            g=sorted([r for r in formal if r['profile']==profile],key=lambda r:r['actual'])
            if not g:continue
            ax.plot([r['actual'] for r in g],[r[k] for r in g],'o-',label=label,color=color)
        ax.set(xlabel='实际输入 (TPS)',title=title)
        ax.grid(alpha=.2);ax.margins(.15)
    axes[0].legend(fontsize=9)
    fig.suptitle('区块容量 10 笔 · 正式单轮观测，独立预热已排除')
    (dest/'figures').mkdir(exist_ok=True)
    fig.savefig(dest/'figures/load.png',dpi=170)
if a['status']=='WAITING_FOR_APPROVAL':
    low,high=a['low'],a['high']
    candidate=dict(search=s.name,source=b.relative_to(root).as_posix(),status=a['status'],cpu=2,period_us=100000,quota_us=15000,capacity=10,low=low,high=high,proposed=list(range(low+20,high,20)),evidence=[r for r in raw if r['profile']=='cpu_015'])
    (out/'candidate.json').write_text(json.dumps(candidate,indent=2))
for r in raw:print(*(r.get(k) for k in 'target actual total ratio delay_ms confirmed coverage timeout pending_series cores throttled periods throttle_s free_mib label'.split()))
