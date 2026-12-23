import csv,datetime as dt,hashlib,json,msvcrt,os,shutil,subprocess as sp,sys,time
from benchmark.config import generate,client,root
from controller.channel import run
from pathlib import Path
def now():return dt.datetime.now(dt.timezone.utc).isoformat()
def load(f):return json.loads(f.read_text(encoding='utf8'))
def save(f,o):
    tmp=f.with_suffix('.writing')
    tmp.write_text(json.dumps(o,indent=2,ensure_ascii=False),encoding='utf8')
    tmp.replace(f)
def sha(f):return hashlib.sha256(f.read_bytes()).hexdigest()
def getsize(f):
    o=load(f)['channel_group']['groups']['Orderer']['values']
    assert o['BatchTimeout']['value']['timeout']=='4s'
    bs=o['BatchSize']['value']
    assert bs['absolute_max_bytes']==bs['preferred_max_bytes']==104857600
    return bs['max_message_count']

from monitor.orderer import verify
from monitor.search_guard import guard
from analysis.search_metrics import measure

def trial(path,r,expected,name,q):
    d=path/'ledger'
    for sub in ['ledger','monitoring','caliper']:(path/sub).mkdir()
    save(path/'cpu_config.json',verify(name,q))
    size=10
    y=(client/'smoke.yaml').read_text().replace('txDuration: 30',f'txDuration: {r["seconds"]}').replace('fixed-load','fixed-rate').replace('transactionLoad: 20','tps: '+r['target'])
    assert f'txDuration: {r["seconds"]}' in y and 'number: 10' in y and 'transactionLoad' not in y
    (path/'benchmark.yaml').write_text(y,encoding='utf8',newline='\n')
    cmd=['node','node_modules/@hyperledger/caliper-cli/caliper.js','launch','manager','--caliper-workspace','.', '--caliper-networkconfig','network.yaml','--caliper-benchconfig',str(path/'benchmark.yaml'),'--caliper-flow-only-test','--caliper-fabric-gateway-enabled','--caliper-report-path',str(path/'caliper/report.html')]
    info=dict(**r,command=cmd,started=now(),config_sha256=sha(path/'benchmark.yaml'),versions=load(root/'upstream/versions.json'),status='preflight')
    save(path/'run.json',info)
    if not (d/'post/peer1.json').exists():
        run('status',d/'pre')
        assert load(d/'pre/peer1.json')==expected,'unexpected ledger'
        assert getsize(d/'pre/before.json')==size
        save(path/'block_config.json',dict(size=size,timeout='4s',height=load(d/'pre/peer1.json')['height']))
        since=now()
        proc=sp.Popen([sys.executable,'-B',str(root/'monitor/resources.py'),str(d)])
        info.update(status='sending');save(path/'run.json',info)
        try:
            with (path/'caliper/caliper.log').open('xb') as log:
                result=sp.Popen(cmd,cwd=client,env=dict(os.environ,FCF_DIR=str(d),NODE_OPTIONS='--require=../../monitor/window.cjs'),stdout=log,stderr=sp.STDOUT)
                try:
                    guard(result,d,name,q,r['no_progress_s'],since,proc)
                except BaseException as err:
                    info.update(status='interrupted',end=now(),reason=repr(err))
                    save(path/'run.json',info)
                    raise
            time.sleep(5)
        finally:
            (d/'stop').touch()
            proc.wait(timeout=6)
        run('status',d/'post')
        assert result.returncode==0
        assert proc.returncode==0 and getsize(d/'post/before.json')==size
    save(path/'monitoring/cpu_after.json',verify(name,q))
    with (d/'audit.log').open('a') as f:
        if not (d/'ledger.json').exists():sp.run(['node',str(root/'monitor/ledger.cjs'),str(d)],cwd=client,stdout=f,stderr=sp.STDOUT,check=True)
        sp.run([sys.executable,'-B',str(root/'monitor/audit.py'),str(d)],stdout=f,stderr=sp.STDOUT,check=True)
    assert len(list(d.glob('start-*.txt')))==10 and load(d/'summary.json')['pending']==0

    result=measure(d,r['seconds'])
    for f in ['seconds.csv','resources.csv']:(d/f).rename(path/'monitoring'/f)
    save(path/'summary.json',result)
    assert (path/'caliper/report.html').stat().st_size
    info.update(status='complete',end=now())
    save(path/'run.json',info)
    return result,load(d/'post/peer1.json')
