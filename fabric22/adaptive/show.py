from pathlib import Path
import csv,json,statistics as stats,os,zipfile,collections,re
os.chdir(Path(__file__).parent)
trials=[];stages=[]
for prefix in ['','validation-']:
 for item,arr in [('trials',trials),('stages',stages)]:
  for r in csv.DictReader(open(prefix+item+'.csv')):
   arr.append({k:v if k in ['mode','rep','checked','sequence'] else float(v) for k,v in r.items()})
assert len(trials)==30 and all(x['checked']=='True' for x in trials)
events={}
for x in trials:
 label=x['rep']+'-'+x['mode']
 path=Path(label)
 cfg=json.loads((path/'test.json').read_text())['test']['rounds'][0]['rateControl']['opts']
 ev=[json.loads(l) for l in (path/'events.jsonl').read_text().splitlines()]
 start=stats.median([int(next(w.open()).split(',')[1]) for w in path.glob('worker*.csv')])
 clock={int(b):__import__('datetime').datetime.fromisoformat(t+'+00:00').timestamp()*1000 for t,b in re.findall(r'(\d+-\d+-\d+ \d+:\d+:\d+\.\d+) UTC .*?Committed block \[(\d+)\]',(path/'peer.log').read_text())}
 c=[(int(b),int(v)) for b,v in re.findall(r'CONFIG (\d+) (\d+)',(path/'audit.log').read_text())]
 assert [v for b,v in c]==[e['change'] for e in ev if 'change' in e]
 events[label]=dict(rates=cfg['rates'],switch=[[0,ev[0]['size']]]+[[round((clock[b]-start)/1000,2),v] for b,v in c],cost=[round(e['seconds'],2) for e in ev if 'change' in e])
data='const trials='+json.dumps(trials)+',stages='+json.dumps(stages)+',events='+json.dumps(events)+';'
Path('自适应实验.html').write_text(Path('layout.html').read_text(encoding='utf8').replace('/*data*/',data),encoding='utf8')
Path('switches.json').write_text(json.dumps(events,indent=2))
with zipfile.ZipFile('自适应实验.zip','w',zipfile.ZIP_DEFLATED) as z:
 for f in ['自适应实验.html','trials.csv','stages.csv','validation-trials.csv','validation-stages.csv','switches.json','summary.py','validation.py','show.py','layout.html','方法说明.md']:z.write(f)
 for f in ['adaptive.py','adaptive2.py','adaptive-audit.js','plan.txt','validate.txt','repeat-data.json','repeat-trials.csv','repeat-summary.csv','prep-adaptive.ps1','fabric-samples/blockchain-network/size.sh','fabric-samples/caliper-workspace/pressure.js','fabric-samples/caliper-workspace/pressure2.js','fabric-samples/caliper-workspace/workload/upload.js']:z.write('../'+f,'source/'+f)
 for d in events:
  for fn in ['test.json','audit.log','events.jsonl','done.json','blocks.csv']:z.write(d+'/'+fn)
 for f in ['figures.py','实验图表.pdf','01-overview.png','02-load.png','03-switches.png','04-blocks.png']:z.write(f)
with zipfile.ZipFile('自适应实验.zip') as z:assert z.testzip() is None
print('requests',sum(x['n'] for x in trials),'changes',sum(x['changes'] for x in trials))
for m in ['10','50','linear','history','feedback']:
 print(m,[(x['totalTPS'],x['ledgerTPS'],x['changes']) for x in trials if x['mode']==m and x['rep'].startswith('hold')])
 print([round(stats.mean(x['validTPS'] for x in stages if x['rep'].startswith('hold') and x['mode']==m and x['target']==r),2) for r in range(50,251,50)])
