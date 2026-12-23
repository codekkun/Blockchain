"""Figure 7. Explicit batch, exclusive lock, one durable attempt per case."""
import csv,datetime as dt,hashlib,json,msvcrt,os,shutil,subprocess as sp,sys,time
from benchmark.config import generate,client,root
from controller.channel import run
from pathlib import Path
if len(sys.argv)!=2 or sys.argv[1] not in ('batch_001','batch_002','batch_003'):sys.exit('explicit batch required')
batch=sys.argv[1]
number=int(batch[-3:])
repeat=f'repeat_{number:02d}'
b=root/'results/01_figure7'/batch
preflight={1:'artifacts/debug/20261222_194542_978276',2:'artifacts/debug/20261222_202457_915834',3:'artifacts/debug/pre-batch3'}[number]
lock=(b/'logs/lock').open('a+b')
msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
def now():return dt.datetime.now(dt.timezone.utc).isoformat()
def load(f):return json.loads(f.read_text())
def save(f,o):
    tmp=f.with_suffix('.writing')
    tmp.write_text(json.dumps(o,indent=2,ensure_ascii=False),encoding='utf8')
    tmp.replace(f)
def sha(f):return hashlib.sha256(f.read_bytes()).hexdigest()
generate()
plan=list(csv.DictReader((b/'plan.csv').open()))
assert len(plan)==25 and {(int(r['size']),int(r['target'])) for r in plan}=={(s,t) for s in range(10,51,10) for t in range(50,251,50)}
vol=load(root/'runtime/active-volumes.json')['volumes']
for n,v in vol.items():
    mounts=json.loads(sp.check_output(['docker','inspect','fcfresh-'+n,'--format','{{json .Mounts}}']))
    assert any(m.get('Name')==f'fcfresh_f7b{number:03d}_'+n==v['name'] and m['Destination'].startswith('/var/hyperledger/production') for m in mounts)
active=root/'runtime/active-channel'
assert load(active/'height1.json')==load(active/'height2.json') and load(active/'height1.json')['height']==7
assert load(active/'global1.json')==load(root/'artifacts/setup/step3.json')['initial_state']
assert (b/'logs/initial.txt').read_text().count('"0",0]')==20
snap=b/'config_snapshot'
files=[root/'configs/01_figure7/figure7.json',root/'runtime/active-volumes.json',root/'configs/common/environment.json',active/'height1.json',active/'global1.json',root/'upstream/versions.json']
for f in files:
    if not (snap/f.name).exists():shutil.copyfile(f,snap/f.name)
    assert sha(f)==sha(snap/f.name)
inputs=[*files,b/'plan.csv',client/'smoke.yaml',client/'network.yaml',client/'profile.json',client/'workload/upload.js',client/'package-lock.json',root/'monitor/window.cjs',root/'monitor/trace.cjs']
hashes={str(f.relative_to(root)):sha(f) for f in inputs}
ck=b/'checkpoint.json'
if not ck.exists():
    save(b/'manifest.json',dict(start=now(),command=f'python -B main.py figure7 --batch {batch}',preflight=preflight,node=sp.check_output(['node','-v'],text=True).strip(),docker=sp.check_output(['docker','info','--format','{{.ServerVersion}} {{.MemTotal}} {{.NCPU}}'],text=True).strip(),hashes=hashes,versions=load(root/'upstream/versions.json')))
    save(ck,dict(done=[],expected=load(active/'height1.json'),status='ready'))
assert load(b/'manifest.json')['hashes']==hashes
state=load(ck)
def update(status,**kw):
    state.update(status=status,time=now(),**kw)
    save(ck,state)
    print(state['time'],len(state['done']),status,state.get('case'),flush=True)
def getsize(f):
    o=load(f)['channel_group']['groups']['Orderer']['values']
    assert o['BatchTimeout']['value']['timeout']=='4s'
    bs=o['BatchSize']['value']
    assert bs['absolute_max_bytes']==bs['preferred_max_bytes']==104857600
    return bs['max_message_count']
def task(r,d):
    case=r['case']; size=int(r['size'])
    y=(client/'smoke.yaml').read_text().replace('fixed-load','fixed-rate').replace('transactionLoad: 20','tps: '+r['target'])
    assert 'txDuration: 30' in y and 'number: 10' in y and 'transactionLoad' not in y
    (d/'benchmark.yaml').write_text(y,encoding='utf8',newline='\n')
    cmd=['node','node_modules/@hyperledger/caliper-cli/caliper.js','launch','manager','--caliper-workspace','.', '--caliper-networkconfig','network.yaml','--caliper-benchconfig',str(d/'benchmark.yaml'),'--caliper-flow-only-test','--caliper-fabric-gateway-enabled','--caliper-report-path',str(d/'report.html')]
    info=dict(**r,command=cmd,started=now(),config_sha256=sha(d/'benchmark.yaml'),versions=load(root/'upstream/versions.json'),status='preflight')
    save(d/'run.json',info)
    if not (d/'post/peer1.json').exists():
        run('status',d/'check')
        assert load(d/'check/peer1.json')==state['expected'],'unexpected ledger'
        if getsize(d/'check/before.json')!=size:run(size,d/'change')
        run('status',d/'pre')
        assert getsize(d/'pre/before.json')==size
        save(d/'block_config.json',dict(size=size,timeout='4s',height=load(d/'pre/peer1.json')['height']))
        since=now()
        proc=sp.Popen([sys.executable,'-B',str(root/'monitor/resources.py'),str(d)])
        update('sending',reason=None)
        try:
            with (d/'caliper.log').open('xb') as log:
                result=sp.run(cmd,cwd=client,env=dict(os.environ,FCF_DIR=str(d),NODE_OPTIONS='--require=../../monitor/window.cjs'),stdout=log,stderr=sp.STDOUT)
            time.sleep(5)
        finally:
            (d/'stop').touch()
            proc.wait(timeout=6)
        with (d/'peer.log').open('xb') as f:
            sp.run(['docker','logs','--since',since,'fcfresh-peer0.org1.example.com'],stdout=f,stderr=sp.STDOUT,check=True)
        run('status',d/'post')
        result.check_returncode()
        assert proc.returncode==0 and getsize(d/'post/before.json')==size
    update('auditing')
    with (d/'audit.log').open('a') as f:
        if not (d/'ledger.json').exists():sp.run(['node',str(root/'monitor/ledger.cjs'),str(d)],cwd=client,stdout=f,stderr=sp.STDOUT,check=True)
        sp.run([sys.executable,'-B',str(root/'monitor/audit.py'),str(d)],stdout=f,stderr=sp.STDOUT,check=True)
    assert len(list(d.glob('start-*.txt')))==10 and load(d/'summary.json')['pending']==0
    info.update(status='complete',end=now())
    save(d/'run.json',info)
for r in plan:
    if r['case'] in state['done']:continue
    if (b/'PAUSE').exists():update('paused');break
    assert min(shutil.disk_usage('C:/').free,shutil.disk_usage(root).free)>10*2**30
    parent=b/'raw'/repeat/r['case']
    prior=sorted(parent.glob('attempt_*'))
    if prior and (prior[-1]/'post/peer1.json').exists():d=prior[-1]
    else:
        d=parent/f'attempt_{len(prior)+1:02}'
        d.mkdir(parents=True)
    update('starting',case=r['case'],path=str(d.relative_to(root)),reason=None)
    try:task(r,d)
    except BaseException as e:
        update('interrupted',reason=repr(e))
        raise
    state['done'].append(r['case'])
    update('checked',expected=load(d/'post/peer1.json'))
else:update('complete')
