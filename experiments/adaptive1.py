import json,shutil,time,msvcrt,csv
from experiments.saturation_search.trial import root,load,sha,save,now,trial,generate,getsize
from experiments.saturation_search.runner import safe
from monitor.orderer import verify,docker
from controller.channel import run
from algorithms.interface import new_trial
from experiments.saturation_search.detector import classify
from experiments.saturation_search.state import configs

def source(base):
    prior=base/'batch_002'
    ck=load(prior/'checkpoint.json')
    assert ck['status']=='COMPLETED' and not ck['inflight']
    previous,=ck['rows']
    assert previous['target']==200 and previous['input_ok'] and previous['ratio']<.95
    summary=prior/previous['path']/'summary.json'
    assert all(previous[k]==v for k,v in load(summary).items())
    assert previous['sent_all']==previous['committed'] and not previous['unresolved']
    return previous,ck['expected'],dict(batch='batch_002',target=200,summary_sha256=sha(summary),checkpoint_sha256=sha(prior/'checkpoint.json'))

def execute(explore=False):
    if not explore:raise SystemExit('Historical run closed. Supplement requires --explore-210.')
    assert __debug__
    lock=(root/'runtime/search.lock').open('a+b')
    msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
    name='fcfresh-orderer.example.com'
    config=root/'configs/03_adaptive/strategy_1/v001/static.json'
    c=load(config)
    assert c['targets']==[200,210,220,230,240,250] and c['strategy']=='strategy_1.v001' and c['preheat'] is False and c['seconds']==60 and c['threshold']==.95
    strategy=root/'algorithms/strategy_1/v001'
    generate()
    for k,v in load(root/'upstream/checksums.json').items():assert sha(root/'runtime/fabric-samples'/k)==v
    for n,v in load(root/'runtime/active-volumes.json')['volumes'].items():
        assert any(m.get('Name')==v['name'] for m in json.loads(docker('inspect','fcfresh-'+n,'--format','{{json .Mounts}}')))
    cpu=verify(name,15000)
    files=[strategy/k for k in ['policy.py','params.json','test_policy.py','design.md','__init__.py']]
    files+=[config,root/'upstream/versions.json',root/'upstream/checksums.json',root/'configs/02_saturation/version3/criteria.json',root/c['baseline']]
    hashes={str(p.relative_to(root)):sha(p) for p in files}
    base=root/'results/03_adaptive/strategy_1/v001/static_load'
    previous,expected,link=source(base)
    assert hashes==load(base/'batch_002/manifest.json')['hashes']
    c.update(targets=[210],stop_after_exploration=True)
    prior=base/'batch_003'
    interrupted=load(prior/'checkpoint.json')
    assert interrupted['status']=='INTERRUPTED' and interrupted['formal_completed']==0
    post=prior/interrupted['inflight']/'ledger/post'
    expected=load(post/'peer1.json')
    assert expected==load(post/'peer2.json') and expected['height']==interrupted['diagnosis']['post_height']
    link.update(retry_of='batch_003',interrupted_sha256=sha(prior/'checkpoint.json'))
    fix=root/'monitor/early_commit.cjs'
    files.append(fix)
    hashes[str(fix.relative_to(root))]=sha(fix)
    c.update(client_fix=fix.name)
    b=base/'batch_004'
    ck=b/'checkpoint.json'
    if not b.exists():
        b.mkdir(parents=True)
        for k in ['logs','config_snapshot','algorithm_snapshot','tables','figures']:(b/k).mkdir()
        for p in files:shutil.copyfile(p,b/('algorithm_snapshot' if p.parent==strategy else 'config_snapshot')/p.name)
        save(b/'manifest.json',dict(start=now(),command='python -B main.py strategy1 --explore-210',source=link,cpu=cpu,versions=load(root/'upstream/versions.json'),hashes=hashes,verification='artifacts/debug/check10',config=c))
        save(ck,dict(status='READY',source=link,rows=[],inflight=None,expected=expected))
        (b/'plan.csv').write_text('kind,target,seconds,condition\nraw,210,60,exploration_only_after_batch_002\n')
    a=load(ck)
    assert load(b/'manifest.json')['hashes']==hashes and not a['inflight'] and a['status'] not in ('COMPLETED','INVALID')
    assert a['source']==link and not a['rows'] and load(b/'manifest.json')['config']==c
    def update(status,**kw):
        a.update(formal_completed=len(a['rows']),status=status,utc=now(),**kw);save(ck,a)
        key=b.relative_to(root).as_posix()
        idx=root/'results/batch_index.csv'
        lines=[x for x in idx.read_text().splitlines() if ','+key+',' not in x]
        lines.append(f'03_adaptive,{b.name},{key},strategy_1.v001-static,plan.csv,{load(b/"manifest.json")["start"]},{status},'+(now() if status in ('COMPLETED','INVALID') else ''))
        tmp=idx.with_suffix('.tmp');tmp.write_text(chr(10).join(lines)+chr(10));tmp.replace(idx)
        print(status,kw,flush=True)
    try:
        plan=[('raw',t,60) for t in c['targets']]
        for kind,t,seconds in plan[len(a['rows']):]:
            if (b/'PAUSE').exists():update('PAUSED');return
            samples=[]
            for _ in range(5):samples.append(safe());time.sleep(1)
            verify(name,15000)
            case=b/kind/'repeat_01'/f'bs010_tps{t}'
            path=case/'attempt_01'
            reset=b/'logs'/f'{kind}_{t}_{time.time_ns()}'
            run('status',reset/'before')
            assert load(reset/'before/peer1.json')==a['expected']
            a['expected']=load(reset/'before/peer1.json')
            if getsize(reset/'before/before.json')!=10:
                run(10,reset/'reset')
                run('status',reset/'check')
                assert getsize(reset/'check/before.json')==10
                h=load(reset/'check/peer1.json')
                assert h['height']==a['expected']['height']+1
                a['expected']=h
                update('READY',expected=h)
            save(reset/'safe.json',dict(free=samples,expected=a['expected']))
            time.sleep(5)
            path.mkdir(parents=True)
            update('RUNNING',inflight=path.relative_to(b).as_posix(),reason=None)
            m,h=trial(path,dict(client_fix=c['client_fix'],strategy=c['strategy'],kind=kind,target=str(t),profile='cpu_015',seconds=seconds,no_progress_s=120),a['expected'],name,15000)
            m['path']=a['inflight']
            assert m['decisions'] or m['status']=='EARLY_STOP_MEMORY'
            growth=m['all_delay']/previous['all_delay']-1 if previous and previous['all_delay'] and m['all_delay'] else None
            m['label']=classify(t,m['actual'],m['total'],m['backlog'],growth,configs()['criteria'])
            a['rows'].append(m)
            print(m,flush=True)
            if not m['input_ok'] or m['ratio'] is None:
                update('INVALID',inflight=None,expected=h,reason='input or ratio unavailable');return
            update('COMPLETED',inflight=None,expected=h,reason='single exploration complete',next_action='STOP')
            return
    except BaseException as err:
        update('INTERRUPTED',reason=repr(err));raise
