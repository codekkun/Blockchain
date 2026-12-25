import json,shutil,time,msvcrt,csv
from experiments.saturation_search.trial import root,load,sha,save,now,trial,generate,getsize
from experiments.saturation_search.runner import safe
from monitor.orderer import verify,docker
from controller.channel import run
from algorithms.interface import new_trial
from experiments.saturation_search.detector import classify
from experiments.saturation_search.state import configs

from algorithms.interface import decide

def finish(rows):
    # First miss buys exactly one exploration point, even at the normal cap.
    return len(rows)>=2 and rows[-2]['ratio']<.95 or rows[-1]['target']==250 and rows[-1]['ratio']>=.95

def check_network(expected,policy):
    out=root/'artifacts/debug/check12'/str(time.time_ns())
    run('status',out/'start')
    assert load(out/'start/peer1.json')==expected
    current=getsize(out/'start/before.json')
    def change(n,tag,old):
        run(n,out/tag)
        assert getsize(out/tag/'after.json')==n
        h=load(out/tag/'peer1.json')
        assert h==load(out/tag/'peer2.json') and h['height']==old['height']+1
        return h
    if current!=10:expected=change(10,'initial',expected)
    high=[decide(policy,200,100,None,n,10) for n in (20,40,60,80)]
    assert high==[10,10,10,50]
    expected=change(high[-1],'expand',expected)
    low=[decide(policy,30,30,.1,2,50) for _ in range(7)]
    assert low==[50]*6+[40]
    expected=change(low[-1],'shrink',expected)
    expected=change(10,'restore',expected)
    save(out/'check.json',dict(high=high,low=low,expected=expected))
    return expected,out.relative_to(root).as_posix()

def execute():
    assert __debug__
    lock=(root/'runtime/search.lock').open('a+b')
    msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
    name='fcfresh-orderer.example.com'
    config=root/'configs/03_adaptive/strategy_3/v001/static.json'
    c=load(config)
    assert c['targets']==[200,210,220,230,240,250] and c['strategy']=='strategy_3.v001' and c['preheat'] is False and c['seconds']==60 and c['threshold']==.95
    strategy=root/'algorithms/strategy_3/v001'
    generate()
    for k,v in load(root/'upstream/checksums.json').items():assert sha(root/'runtime/fabric-samples'/k)==v
    for n,v in load(root/'runtime/active-volumes.json')['volumes'].items():
        assert any(m.get('Name')==v['name'] for m in json.loads(docker('inspect','fcfresh-'+n,'--format','{{json .Mounts}}')))
    cpu=verify(name,15000)
    files=[strategy/k for k in ['policy.py','params.json','test_policy.py','design.md','__init__.py']]
    files+=[config,root/'upstream/versions.json',root/'upstream/checksums.json',root/'configs/02_saturation/version3/criteria.json',root/c['baseline']]
    files.extend([root/'monitor/early_commit.cjs',root/'experiments/adaptive3.py',root/'controller/adaptive.py',root/'experiments/saturation_search/trial.py'])
    hashes={str(p.relative_to(root)):sha(p) for p in files}
    assert c['client_fix']=='early_commit.cjs' and c['exploration_only_limit']==260 and c['exploration_step']==10
    base=root/'results/03_adaptive/strategy_3/v001/static_load'
    b=base/'batch_001'
    last=root/'results/03_adaptive/strategy_2/v002/static_load/batch_001/checkpoint.json'
    state=load(last)
    assert state['status']=='COMPLETED' and not state['rows'][-1]['unresolved']
    link=dict(ledger_origin=last.relative_to(root).as_posix(),sha256=sha(last))
    ck=b/'checkpoint.json'
    if not b.exists():
        safe()
        policy=new_trial(c['strategy'])
        assert policy
        expected,verification=check_network(state['expected'],policy)
        b.mkdir(parents=True)
        for k in ['logs','config_snapshot','algorithm_snapshot','tables','figures']:(b/k).mkdir()
        for p in files:shutil.copyfile(p,b/('algorithm_snapshot' if p.parent==strategy else 'config_snapshot')/p.name)
        save(b/'manifest.json',dict(start=now(),command='python -B main.py strategy3',source=link,cpu=cpu,versions=load(root/'upstream/versions.json'),hashes=hashes,verification=verification,config=c))
        save(ck,dict(status='READY',source=link,rows=[],inflight=None,expected=expected))
        (b/'plan.csv').write_text('kind,target,seconds,condition\n'+''.join(
            f'raw,{t},60,{rule}\n' for t,rule in [(200,'first')]+[(v,'tracking_or_first_exploration') for v in range(210,251,10)]+[(260,'first_miss_at_250_only')]))
    a=load(ck)
    assert load(b/'manifest.json')['hashes']==hashes and not a['inflight'] and a['status'] not in ('COMPLETED','INVALID')
    assert a['source']==link and load(b/'manifest.json')['config']==c
    def update(status,**kw):
        a.update(formal_completed=len(a['rows']),status=status,utc=now(),**kw);save(ck,a)
        key=b.relative_to(root).as_posix()
        idx=root/'results/batch_index.csv'
        lines=[x for x in idx.read_text().splitlines() if ','+key+',' not in x]
        lines.append(f'03_adaptive,{b.name},{key},strategy_3.v001-static,plan.csv,{load(b/"manifest.json")["start"]},{status},'+(now() if status in ('COMPLETED','INVALID') else ''))
        tmp=idx.with_suffix('.tmp');tmp.write_text(chr(10).join(lines)+chr(10));tmp.replace(idx)
        print(status,kw,flush=True)
    try:
        plan=[('raw',t,60) for t in c['targets']+[260]]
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
            m,h=trial(path,dict(client_fix=c['client_fix'],strategy=c['strategy'],kind=kind,target=str(t),profile='cpu_015',seconds=seconds,no_progress_s=c['no_progress_s']),a['expected'],name,15000)
            m['path']=a['inflight']
            assert m['decisions'] or m['status']=='EARLY_STOP_MEMORY'
            previous=a['rows'][-1] if a['rows'] else None
            m['exploration']=bool(previous and previous['ratio']<.95)
            growth=m['all_delay']/previous['all_delay']-1 if previous and previous['all_delay'] and m['all_delay'] else None
            m['label']=classify(t,m['actual'],m['total'],m['backlog'],growth,configs()['criteria'])
            a['rows'].append(m)
            print(m,flush=True)
            if not m['input_ok'] or m['ratio'] is None:
                update('INVALID',inflight=None,expected=h,reason='input or ratio unavailable');return
            if finish(a['rows']):
                update('COMPLETED',inflight=None,expected=h,reason='exploration complete' if m['exploration'] else 'cap',next_action='STOP')
                return
            update('VERIFIED',inflight=None,expected=h,next_action=t+10)
    except BaseException as err:
        update('INTERRUPTED',reason=repr(err));raise
