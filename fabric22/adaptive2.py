import json,time,csv,statistics as st,re,os,subprocess as sp,sys
from pathlib import Path
root=Path(__file__).resolve().parent
os.chdir(root)
work=root/'fabric-samples/caliper-workspace'
dep=(root/'../.deps/caliper/node_modules').resolve()
os.environ.update(NODE_PATH=str(dep),NODE_OPTIONS='--dns-result-order=ipv4first')
D=json.load(open('repeat-data.json'))
B=[10,20,30,40,50]
curve={}
for rate in range(50,251,50):
 scores={}
 for b in B:
  a=[x for x in D if x['rate']==rate and x['size']==b]
  scores[b]=(st.median(x['totalTPS'] for x in a),st.mean(x['successfulTPS'] for x in a))
 top=max(v[0] for v in scores.values())
 curve[rate]=max((b for b in B if scores[b][0]>=.98*top),key=lambda b:scores[b][1])
def choose(mode,tps,b,backlog):
 if mode.isdigit():return b
 bucket=max(50,min(250,round(tps/50)*50))
 if mode=='linear':return bucket//5
 if mode=='history':return curve[bucket]
 if mode=='feedback':
  if tps<125:return 10
  if backlog>max(20,0.12*tps):return min(50,b+10)
  if backlog<max(5,0.04*tps):return max(10,b-10)
  return b
 raise ValueError(mode)
def size(b):
 cmd=['docker','run','--rm','--network','container:fcrepro22-bridge','-v',str(root/'fabric-samples')+':/lab','-w','/lab/blockchain-network','-e','FABRIC_CFG_PATH=/lab/config','hyperledger/fabric-tools:2.2.15','bash','size.sh',str(b)]
 x=sp.run(cmd,stdout=sp.PIPE,stderr=sp.STDOUT,timeout=50)
 if x.returncode:raise RuntimeError(x.stdout[-800:])
 h=[json.loads(s) for s in re.findall(rb'Blockchain info: (\{.*?\})',x.stdout)]
 assert len(h)==2
 return h
def monitor(out):
 t=[];v=0;backlog=0
 for i in range(10):
  f=out/f'worker{i}.csv'
  if not f.exists():return None
  lines=f.read_text().splitlines()
  if not lines:return None
  rows=[list(map(int,l.split(','))) for l in lines[-15:] if l.count(',')==3 and l[-1].isdigit()]
  if not rows:return None
  a=rows[-1];t.append(a[1]);backlog+=max(0,a[2]-a[3])
  past=[p for p in rows if p[0]<=a[0]-2000]
  if not past:return None
  p=past[-1];v+=1000*(a[2]-p[2])/(a[0]-p[0])
 return st.median(t),v,backlog
def run(label,mode,rates,seconds):
 out=root/'adaptive'/label
 if (out/'done.json').exists():return
 out.mkdir(parents=True)
 b=int(mode) if mode.isdigit() else 10
 h=size(b)
 assert h[0]==h[1]
 start=h[0]['height']
 dur=len(rates)*seconds
 spec=dict(test=dict(name='FedChain',description='Variable load',workers=dict(type='local',number=10),rounds=[dict(label='upload',txDuration=dur,rateControl=dict(type='pressure2.js',opts=dict(rates=rates,seconds=seconds)),workload=dict(module='workload/upload.js',arguments=dict(contractId='fedchain')))]))
 (out/'test.json').write_text(json.dumps(spec))
 os.environ['FC_DIR']=str(out)
 cmd=['node',str(dep/'@hyperledger/caliper-cli/caliper.js'),'launch','manager','--caliper-workspace','.','--caliper-networkconfig','local.yaml','--caliper-benchconfig',str(out/'test.json'),'--caliper-flow-only-test','--caliper-fabric-gateway-enabled','--caliper-report-path',str(out/'caliper.html')]
 def log(**kw):
  with (out/'events.jsonl').open('a') as f:print(json.dumps(dict(ms=int(time.time()*1000),**kw)),file=f)
 log(mode=mode,start=start,size=b,curve=curve)
 print(label,start,flush=True)
 last=None;pending=0;since=0;changes=[]
 wall=int(time.time())-10
 with (out/'caliper.log').open('wb') as f:
  proc=sp.Popen(cmd,cwd=work,stdout=f,stderr=sp.STDOUT)
  try:
   while proc.poll() is None:
    time.sleep(.5)
    sample=monitor(out)
    if not sample:continue
    origin,tps,backlog=sample
    elapsed=time.time()-origin/1000
    if elapsed>dur:continue
    target=choose(mode,tps,b,backlog)
    log(tps=round(tps,2),backlog=backlog,elapsed=elapsed,size=b,target=target)
    pending=pending+1 if target==last else 1
    last=target
    if target!=b and pending>=2 and elapsed-since>=5:
     stime=time.time()
     size(target)
     b=target;since=elapsed;pending=0;changes.append(b)
     log(change=b,seconds=time.time()-stime)
  finally:proc.wait()
 assert (out/'caliper.html').exists(),label
 time.sleep(4.5)
 with (out/'peer.log').open('wb') as dest:
  reader=sp.Popen(['docker','logs','--since',str(wall),'peer0.org1.example.com'],stdout=sp.PIPE,stderr=sp.STDOUT)
  for line in reader.stdout:
   if b'Committed block' in line and b'mychannel' in line:dest.write(line)
  reader.wait()
 with (out/'audit.log').open('wb') as f:
  sp.run(['node','adaptive-audit.js',str(start),str(out/'blocks')],check=True,stdout=f,stderr=sp.STDOUT)
 configs=[int(x) for x in re.findall(r'CONFIG \d+ (\d+)',(out/'audit.log').read_text())]
 assert configs==changes,(configs,changes)
 result=next(l for l in (out/'caliper.log').open(encoding='utf8',errors='ignore') if l.startswith('| upload'))
 print(result,configs,flush=True)
 (out/'done.json').write_text(json.dumps(dict(result=result,changes=changes,start=start)))
if __name__=='__main__':
 try:
  for line in Path(sys.argv[1]).read_text().splitlines():
   label,mode,sec,*rates=line.split()
   run(label,mode,list(map(int,rates)),int(sec))
 finally:size(10)

