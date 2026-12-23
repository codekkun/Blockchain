from config import generate,root,client,rt
import os,subprocess as sp,time,sys,json,shutil,datetime as dt,hashlib
sys.path.insert(0,str(root))
from controller.channel import run
generate()
out=root/'artifacts/smoke_tests'/time.strftime('%Y%m%d_%H%M%S')
out.mkdir(exist_ok=False)
print(out,flush=True)
cmd=['node','node_modules/@hyperledger/caliper-cli/caliper.js','launch','manager','--caliper-workspace','.', '--caliper-networkconfig','network.yaml','--caliper-benchconfig','smoke.yaml','--caliper-flow-only-test','--caliper-fabric-gateway-enabled','--caliper-report-path',str(out/'report.html')]
def checkpoint(status,reason=None):
    (out/'checkpoint.json').write_text(json.dumps(dict(status=status,reason=reason,path=str(out),command=cmd,versions=json.loads((root/'upstream/versions.json').read_text()),hashes={x:hashlib.sha256((client/x).read_bytes()).hexdigest() for x in ('network.yaml','profile.json','smoke.yaml','workload/upload.js','package-lock.json')}),indent=2))
checkpoint('preflight')
try:
    run('status',out/'pre')
    assert json.loads((out/'pre/before.json').read_text())['channel_group']['groups']['Orderer']['values']['BatchSize']['value']['max_message_count']==10
    shutil.copy(client/'smoke.yaml',out/'benchmark.yaml')
    env=dict(os.environ,FCF_DIR=str(out),NODE_OPTIONS='--require=../../monitor/trace.cjs')
    since=dt.datetime.now(dt.timezone.utc).isoformat()
    checkpoint('running')
    proc=sp.Popen([sys.executable,'-B',str(root/'monitor/resources.py'),str(out)])
    try:
        with (out/'caliper.log').open('wb') as log:
            result=sp.run(cmd,cwd=client,env=env,stdout=log,stderr=sp.STDOUT)
        time.sleep(5)
    finally:
        (out/'stop').touch()
        proc.wait(timeout=5)
    run('status',out/'post')
    with (out/'peer.log').open('wb') as f:
        sp.run(['docker','logs','--since',since,'fcfresh-peer0.org1.example.com'],stdout=f,stderr=sp.STDOUT,check=True)
    result.check_returncode()
    if not list(out.glob('tx-*.jsonl')) or proc.returncode: raise RuntimeError('missing telemetry')
    checkpoint('awaiting_audit')
    sp.run(['node',str(root/'monitor/ledger.cjs'),str(out)],cwd=client,check=True)
    sp.run([sys.executable,'-B',str(root/'monitor/audit.py'),str(out)],cwd=root,check=True)
except BaseException as e:
    checkpoint('interrupted',str(e))
    raise
