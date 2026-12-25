import time,msvcrt,shutil,csv,json
from .runner import safe
from .trial import root,load,save,now,sha,trial,generate,getsize
from .state import configs
from .detector import classify
from monitor.orderer import verify,docker

def advance(low,high,point,label):
    if label=='TRACKING':low=point;delta=20
    elif label=='OVERLOAD_CANDIDATE':high=point;delta=-20
    else:return low,high,None
    return low,high,point+delta if high-low>20 else None

def execute(sid):
    if not __debug__ or sid!='search_003':raise ValueError()
    lock=(root/'runtime/search.lock').open('a+b')
    msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
    s=root/'results/02_saturation'/sid
    ck=s/'checkpoint.json';a=load(ck)
    assert a['status']=='WAITING_FOR_APPROVAL' and a['stage']=='9A'
    source=s/a['candidate'];candidate=load(source)
    low,high,target=[candidate[k] for k in ('low','high','midpoint')]
    assert (low,high,target)==(100,200,150)
    cfg=configs();f=cfg['fine']
    assert f==dict(capacity=10,workers=10,step=20,seconds=30,warmup=10,window=10,repeats=1,cooldown=5,requires_explicit_approval=True)
    for k in cfg:assert sha(root/'configs/02_saturation/version3'/(k+'.json'))==a['hashes'][k+'.json']
    name=cfg['cpu_profiles']['container']
    pre=root/'artifacts/debug/pre9b'
    assert load(pre/'peer1.json')==load(pre/'peer2.json')==a['expected'] and getsize(pre/'before.json')==10
    for n,v in load(root/'runtime/active-volumes.json')['volumes'].items():
        assert any(m.get('Name')==v['name']=='fcfresh_search_003_cpu_015_'+n for m in json.loads(docker('inspect','fcfresh-'+n,'--format','{{json .Mounts}}')))
    generate()
    for k,v in load(root/'upstream/checksums.json').items():assert sha(root/'runtime/fabric-samples'/k)==v
    cpu=verify(name,15000)
    b=s/'02_fine/batch_001';b.mkdir(parents=True)
    (b/'logs').mkdir()
    shutil.copytree(s/'config_snapshot',b/'config_snapshot')
    shutil.copyfile(ck,b/'config_snapshot/approved_source.json')
    shutil.copyfile(source,b/'config_snapshot/candidate.json')
    start=now()
    save(b/'manifest.json',dict(start=start,command='python -B main.py saturation --capacity 10 --fine-approved '+sid,cpu=cpu,hashes=a['hashes'],source=candidate['source'],approval='explicit 9B',versions=load(root/'upstream/versions.json')))
    a.update(stage='9B',fine=[],waiting=False,approval=start,source_candidate=a['candidate'],batch=b.relative_to(root).as_posix())
    idx=root/'results/batch_index.csv'
    def update(status,reason):
        a.update(status=status,reason=reason,time=now(),low=low,high=high,next=target if status=='FINE_RUNNING' else 'stop')
        save(b/'checkpoint.json',a);save(ck,a)
        key=a['batch']
        lines=[x for x in idx.read_text().splitlines() if ','+key+',' not in x]
        lines.append(f'02_saturation,batch_001,{key},fine-cap10-cpu_015,plan.csv,{start},{status},'+(now() if status=='COMPLETED' else ''))
        tmp=idx.with_suffix('.tmp');tmp.write_text(chr(10).join(lines)+chr(10));tmp.replace(idx)
        print(status,reason,low,high,target,flush=True)
    refs=[r for r in a['completed'] if r['kind']=='raw']
    try:
        with (b/'plan.csv').open('x') as stream:print('order,target,seconds',file=stream)
        while target:
            assert low<target<high
            path=b/'raw'/f'tps{target}'/'attempt_01'
            with (b/'plan.csv').open('a') as stream:print(len(a['fine'])+1,target,30,sep=',',file=stream)
            update('FINE_RUNNING','preflight')
            samples=[]
            for _ in range(5):samples.append(safe());time.sleep(1)
            with (b/'logs/recovery.jsonl').open('a') as stream:print(json.dumps([now(),samples]),file=stream)
            verify(name,15000);time.sleep(5)
            if (s/'PAUSE').exists():raise RuntimeError('paused')
            path.mkdir(parents=True)
            a['inflight']=path.relative_to(s).as_posix()
            update('FINE_RUNNING','measuring')
            m,h=trial(path,dict(kind='fine',target=str(target),profile='cpu_015',seconds=30,no_progress_s=cfg['coarse']['no_progress_s']),a['expected'],name,15000)
            ref=max((z for z in refs+a['fine'] if z['target']<target),key=lambda z:z['target'])
            growth=m['delay']/ref['delay']-1 if m['delay'] and ref['delay'] else None
            label=classify(target,m['actual'],m['total'],m['backlog'],growth,cfg['criteria']) if m['send_s']==30 else 'UNCERTAIN'
            m.update(label=label,delay_growth=growth,reference=ref['target'],path=a['inflight'])
            a['fine'].append(m);a.update(expected=h,inflight=None)
            low,high,target=advance(low,high,target,label)
            update('FINE_RUNNING',label)
        a['confirmed_interval']=label in ('TRACKING','OVERLOAD_CANDIDATE') and high-low<=20
        update('COMPLETED','boundary' if a['confirmed_interval'] else 'uncertain')
    except BaseException as ex:
        update('INTERRUPTED',repr(ex));raise

def continue_retry():
    assert __debug__
    lock=(root/'runtime/search.lock').open('a+b')
    msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
    cfg=configs();name=cfg['cpu_profiles']['container']
    s=root/'results/02_saturation/search_003';b=s/'02_fine/batch_001'
    ck=s/'checkpoint.json';a=load(ck)
    assert a['status']=='INTERRUPTED' and not a['fine'] and a['stage']=='9B'
    for k in cfg:assert sha(root/'configs/02_saturation/version3'/(k+'.json'))==a['hashes'][k+'.json']
    path=b/'raw/tps150/attempt_02'
    assert load(path/'ledger/pre/peer1.json')==load(path.parent/'attempt_01/ledger/post/peer1.json')
    m=load(path/'summary.json')
    label=classify(150,m['actual'],m['total'],m['backlog'],None,cfg['criteria'])
    assert label=='TRACKING' and m['committed']==m['sent_all']==4510
    for p in [s,b]:shutil.copyfile(p/'checkpoint.json',p/'checkpoint_attempt01.json')
    shutil.copyfile(b/'report.md',b/'report_attempt01.md')
    m.update(label=label,attempt='attempt_02',path=path.relative_to(s).as_posix(),reference=100)
    a.update(fine=[m],inflight=None,expected=load(path/'ledger/post/peer1.json'),approval_retry=now())
    low,high,target=advance(100,200,150,label)
    start=load(b/'manifest.json')['start']
    idx=root/'results/batch_index.csv'
    def update(status,reason):
        a.update(status=status,reason=reason,time=now(),low=low,high=high,next=target if status=='FINE_RUNNING' else 'stop')
        save(b/'checkpoint.json',a);save(ck,a)
        key=a['batch']
        lines=[x for x in idx.read_text().splitlines() if ','+key+',' not in x]
        lines.append(f'02_saturation,batch_001,{key},fine-cap10-cpu_015,plan.csv,{start},{status},'+(now() if status=='COMPLETED' else ''))
        tmp=idx.with_suffix('.tmp');tmp.write_text(chr(10).join(lines)+chr(10));tmp.replace(idx)
        print(status,reason,low,high,target,flush=True)
    refs=[r for r in a['completed'] if r['kind']=='raw']
    try:
        update('FINE_RUNNING','150 retry verified')
        while target:
            assert low<target<high
            path=b/'raw'/f'tps{target}'/'attempt_01'
            with (b/'plan.csv').open('a') as stream:print(len(a['fine'])+1,target,30,sep=',',file=stream)
            update('FINE_RUNNING','preflight')
            samples=[]
            for _ in range(5):samples.append(safe());time.sleep(1)
            with (b/'logs/recovery.jsonl').open('a') as stream:print(json.dumps([now(),samples]),file=stream)
            verify(name,15000);time.sleep(5)
            if (s/'PAUSE').exists():raise RuntimeError('paused')
            path.mkdir(parents=True)
            a['inflight']=path.relative_to(s).as_posix()
            update('FINE_RUNNING','measuring')
            m,h=trial(path,dict(kind='fine',target=str(target),profile='cpu_015',seconds=30,no_progress_s=cfg['coarse']['no_progress_s']),a['expected'],name,15000)
            ref=max((z for z in refs+a['fine'] if z['target']<target),key=lambda z:z['target'])
            growth=m['delay']/ref['delay']-1 if m['delay'] and ref['delay'] else None
            label=classify(target,m['actual'],m['total'],m['backlog'],growth,cfg['criteria']) if m['send_s']==30 else 'UNCERTAIN'
            m.update(label=label,delay_growth=growth,reference=ref['target'],path=a['inflight'])
            a['fine'].append(m);a.update(expected=h,inflight=None)
            low,high,target=advance(low,high,target,label)
            update('FINE_RUNNING',label)
        a['confirmed_interval']=label in ('TRACKING','OVERLOAD_CANDIDATE') and high-low<=20
        update('COMPLETED','boundary' if a['confirmed_interval'] else 'uncertain')
    except BaseException as ex:
        update('INTERRUPTED',repr(ex));raise
