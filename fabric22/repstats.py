import csv,collections,statistics,json,sys,re,os
from pathlib import Path
os.chdir(Path(__file__).parent)
stats=[]
def summarize(path):
 name=path.stem
 trial,size,rate=name.split('-')
 log=path.with_suffix('.log').read_text(encoding='utf8')
 a=next(l for l in log.splitlines() if l.startswith('| upload')).split('|')
 s,f=int(a[2]),int(a[3])
 rows=list(csv.DictReader(path.open()))
 ok={r['txid'] for r in rows if r['validationCode']=='0'}
 bad={r['txid'] for r in rows if r['validationCode']=='11'}
 timeouts=set(re.findall(r'commit failure for transaction "([a-f0-9]{64})": TimeoutError',log))
 conflicts=set(re.findall(r'Commit of transaction ([a-f0-9]{64}) failed .*?MVCC_READ_CONFLICT',log))
 rejected=log.count('with error: Error: No valid responses from any peers.')
 blocks=collections.Counter(r['block'] for r in rows)
 assert max(blocks.values())<=int(size) and len(ok|bad)==len(rows) and all(r['operation']=='UpdateLocalModel' for r in rows)
 missed=set(re.findall(r'commit failure for transaction "([a-f0-9]{64})": Error: No successful events received',log))
 uncertain=missed|timeouts
 checked=(len(ok-uncertain)==s and bad-uncertain==conflicts and s+f==len(rows)+rejected and uncertain<=ok|bad and not conflicts&uncertain)
 if prefix=='tri':print(name,'missing events',len(missed),'valid of missing',len(ok&missed),'valid of timeout',len(ok&timeouts),'unaccounted',s+f-len(rows)-rejected)
 keys=set();same=0; spans=collections.defaultdict(list)
 for r in rows:
  key=(r['block'],r['org'])
  if key in keys and r['txid'] in bad:same+=1
  keys.add(key)
  spans[(r['org'],r['round'])].append(int(r['timestamp']))
 spread=[max(t)-min(t) for t in spans.values() if len(t)==10]
 return dict(label=name,rate=int(rate),size=int(size),send=float(a[4]),totalTPS=float(a[8]),successfulTPS=round(float(a[8])*s/(s+f),3),latency=float(a[7]),validPct=round(len(ok)*100/(s+f),3),requests=s+f,valid=len(ok),mvcc=len(bad),sameBlock=same,notInBlock=s+f-len(rows),timeouts=len(timeouts),timeoutsValid=len(ok&timeouts),first=int(rows[0]['block']),last=int(rows[-1]['block']),blocks=len(blocks),tenRequests=len(spread),medianSpanMs=statistics.median(spread) if spread else '',checked=checked)
def write(fn,rows):
 with open(fn,'w',newline='') as out:
  w=csv.DictWriter(out,fieldnames=rows[0]);w.writeheader();w.writerows(rows)
prefix=sys.argv[1] if len(sys.argv)>1 else 'repeat'
cache={x['label']:x for x in json.loads(Path(prefix+'-data.json').read_text())} if Path(prefix+'-data.json').exists() else {}
if prefix=='tri':cache={}
for pat in (['fig7-*.csv','rep?-*.csv'] if prefix=='repeat' else ['tri?-*.csv']):
 for p in Path('.').glob(pat):
  if p.stem not in cache:cache[p.stem]=summarize(p)
stats=sorted(cache.values(),key=lambda x:(x['rate'],x['size'],x['label']))
if not stats:
 raise SystemExit("No raw trial files or cached data. Historical results left unchanged.")
Path(prefix+'-data.json').write_text(json.dumps(stats))
write(prefix+'-trials.csv',stats)
summary=[]
for k in sorted(set((x['rate'],x['size']) for x in stats)):
 a=[x for x in stats if (x['rate'],x['size'])==k]
 r=dict(rate=k[0],size=k[1],n=len(a),timeoutRuns=sum(x['timeouts']>0 for x in a))
 for key in ['totalTPS','latency','successfulTPS','valid','validPct','notInBlock']:
  vals=[x[key] for x in a]
  for fun in [statistics.mean,statistics.pstdev,min,max]:
   r[key+'_'+fun.__name__]=round(fun(vals),4)
 summary.append(r)
write(prefix+'-summary.csv',summary)
print(len(stats),[x['label'] for x in stats if not x['checked']])
print({key:sum(x[key] for x in stats) for key in ['requests','valid','mvcc','sameBlock','notInBlock','timeouts','timeoutsValid']})
for x in summary:
 if x['rate']==200 or x['size']==50:print(*[x[k] for k in ['rate','size','n','timeoutRuns','totalTPS_mean','latency_mean','valid_mean','validPct_mean']])
