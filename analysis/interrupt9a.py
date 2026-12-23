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
def load(p):return json.loads(p.read_text(encoding='utf8'))
s=root/'results/02_saturation/search_001'
b=s/'01_coarse/cpu_050/batch_001'
d=b/'warmup/tps300/attempt_01'
l=d/'ledger'
assert load(b/'checkpoint.json')['status']=='INTERRUPTED'
x=[json.loads(line) for f in l.glob('tx-*.jsonl') for line in f.read_text().splitlines()]
ids={r[0] for r in x if len(r)==4}
done={r[0] for r in x if len(r)==6}
chain={r[1] for r in load(l/'ledger.json')}
assert done<=chain<=ids
cpu=list(csv.DictReader((d/'monitoring/cpu.csv').open()))
res=list(csv.DictReader((l/'resources.csv').open()))
def delta(k):return int(cpu[-1][k])-int(cpu[0][k])
row=dict(profile='cpu_050',kind='warmup',target=300,status='INTERRUPTED',sent=len(ids),committed=len(chain),confirmed=len(done),actual_tps=None,total_tps=None,ratio=None,delay=None,observed_ms=delta('epoch_ms'),usage_us=delta('usage_usec'),periods=delta('nr_periods'),throttled=delta('nr_throttled'),throttle_us=delta('throttled_usec'),min_free_mib=min(int(r['ram_bytes'])-int(r['used_bytes']) for r in res)/2**20)
print(row)
out=s/'01_coarse/summary'
tables=b/'tables'
for p in [out,tables]:
    p.mkdir(exist_ok=True)
    with (p/'trials.csv').open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(row));w.writeheader();w.writerow(row)
    (p/'trials.json').write_text(json.dumps([row],indent=2))
with (tables/'reconciliation.csv').open('w',newline='') as f:
    w=csv.writer(f);w.writerow(['txid','committed','client_confirmed'])
    for t in sorted(ids):w.writerow([t,int(t in chain),int(t in done)])
fig,(ax,ax2)=plt.subplots(1,2,figsize=(10,4),layout='constrained')
bars=ax.bar(['已发记录','已进块','已收到确认'],[len(ids),len(chain),len(done)],color=['#33597f','#00877d','#d58a35'])
ax.bar_label(bars);ax.set_ylim(0,330);ax.set_ylabel('交易数（笔）')
ax2.plot([(int(r['epoch_ms'])-int(cpu[0]['epoch_ms']))/1000 for r in cpu],[int(r['throttled_usec'])/1000 for r in cpu],marker='o',color='#33597f')
ax2.set(xlabel='距首个采样点（秒）',ylabel='累计限流时间（毫秒）')
fig.suptitle('Orderer 0.5 核  |  300 TPS 预热中断现场，未形成稳态窗口',fontsize=14)
for p in [out,b]:
    (p/'figures').mkdir(exist_ok=True)
    fig.savefig(p/'figures/interruption.png',dpi=160)
