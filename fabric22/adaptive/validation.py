import json,csv,re,statistics as st,datetime as dt,os
from pathlib import Path
from collections import Counter
os.chdir(Path(__file__).parent)
trials=[];steps=[]
for f in sorted(Path('.').glob('hold*/done.json')):
 p=f.parent;rep,mode=p.name.split('-')
 d=json.loads(f.read_text());a=d['result'].split('|')
 s,n=int(a[2]),int(a[2])+int(a[3])
 rows=list(csv.DictReader((p/'blocks.csv').open()))
 assert len({x['txid'] for x in rows})==len(rows) and all(x['operation']=='UpdateLocalModel' for x in rows)
 times={int(b):dt.datetime.fromisoformat(t+'+00:00').timestamp() for t,b in re.findall(r'(\d+-\d+-\d+ \d+:\d+:\d+\.\d+) UTC .*?Committed block \[(\d+)\]',(p/'peer.log').read_text())}
 conf=[(int(b),int(v)) for b,v in re.findall(r'CONFIG (\d+) (\d+)',(p/'audit.log').read_text())]
 initial=int(mode) if mode.isdigit() else 10
 active=initial;pos=0
 for b,c in Counter(int(x['block']) for x in rows).items():
  while pos<len(conf) and b>conf[pos][0]:active=conf[pos][1];pos+=1
  assert c<=active and b in times,(p,b,c,active)
 ok={x['txid'] for x in rows if x['validationCode']=='0'}
 bad={x['txid'] for x in rows if x['validationCode']=='11'}
 assert len(ok|bad)==len(rows)
 log=(p/'caliper.log').read_text(encoding='utf8',errors='replace')
 timeout=set(re.findall(r'commit failure for transaction "([a-f0-9]{64})": TimeoutError',log))
 lost=set(re.findall(r'commit failure for transaction "([a-f0-9]{64})": Error: No successful events received',log))
 mvcc=set(re.findall(r'Commit of transaction ([a-f0-9]{64}) failed .*?MVCC_READ_CONFLICT',log))
 miss=lost|timeout
 checked=(bad-miss==mvcc and len(ok-miss)==s and miss<=ok|bad and len(rows)+log.count('with error: Error: No valid responses from any peers.')==n)
 starts=[int(next(w.open()).split(',')[1])/1000 for w in p.glob('worker*.csv')]
 assert len(starts)==10
 origin=st.median(starts)
 spec=json.loads((p/'test.json').read_text())['test']['rounds'][0]['rateControl']['opts']
 sec=spec['seconds'];duration=sec*len(spec['rates'])
 commits=[(times[int(x['block'])]-origin,x['txid'] in ok) for x in rows]
 for j,r in enumerate(spec['rates']):
  chunk=[v for t,v in commits if j*sec<=t<(j+1)*sec]
  steps.append(dict(rep=rep,mode=mode,target=r,seq=j+1,blockTPS=round(len(chunk)/sec,3),validTPS=round(sum(chunk)/sec,3)))
 wall=max(duration,max(t for t,v in commits))
 trials.append(dict(rep=rep,mode=mode,n=n,send=float(a[4]),totalTPS=float(a[8]),successfulTPS=round(float(a[8])*s/n,3),ledgerTPS=round(len(ok)/wall,3),latency=float(a[7]),valid=len(ok),conflicts=len(bad),excluded=n-len(rows),timeouts=len(timeout),missed=len(lost),checked=checked,changes=len(conf),sequence='-'.join(map(str,[initial]+d['changes'])),blockEnd=round(wall,3)))
if not trials or not steps:
 raise SystemExit("Missing hold*/done.json or stages. Historical CSVs left unchanged.")
if not all(x['checked'] for x in trials):
 raise SystemExit("Unverified trials. Historical CSVs left unchanged.")
if Path('validation-trials.csv').exists() and len(trials)<len(list(csv.DictReader(Path('validation-trials.csv').read_text().splitlines()))):
 raise SystemExit("Incomplete trial set. Historical CSVs left unchanged.")
for name,table in [('trials',trials),('stages',steps)]:
 with open('validation-'+name+'.csv','w',newline='') as out:
  w=csv.DictWriter(out,fieldnames=table[0]);w.writeheader();w.writerows(table)
print(len(trials),'unchecked',[x['rep']+x['mode'] for x in trials if not x['checked']])
for m in sorted(set(x['mode'] for x in trials)):
 q=[x for x in trials if x['mode']==m]
 print(m,len(q),*[round(st.mean(x[k] for x in q),3) for k in ['totalTPS','successfulTPS','ledgerTPS','valid','latency','changes','timeouts']])

