import csv,json,shutil,subprocess as sp,time,msvcrt,ctypes
from .trial import now,sha,load,save,trial,generate,client,root
from .state import configs,next_search
from .coarse import point,decision,next_action
from monitor.orderer import inspect,verify,docker

def safe():
    buf=(ctypes.c_ulonglong*8)()
    buf[0]=64
    assert ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(buf)) and buf[2]>250*2**20
    assert min(shutil.disk_usage('C:/').free,shutil.disk_usage(root).free)>10*2**30
    return buf[2]

def index(b,status):
    f=root/'results/batch_index.csv'
    key=b.relative_to(root).as_posix()
    lines=f.read_text().splitlines()
    row=f'02_saturation,{b.name},{key},coarse-cap10-{b.parent.name},plan.csv,{load(b/"manifest.json")["batch_start"]},{status},'
    if status=='COMPLETED':row+=now()
    lines=[l for l in lines if ','+key+',' not in l]+[row]
    tmp=f.with_suffix('.tmp')
    tmp.write_text(chr(10).join(lines)+chr(10),newline='')
    tmp.replace(f)

def execute(sid,resume,recover=False):
    if not __import__('re').fullmatch(r'search_[0-9]{3,}',sid) or int(sid[7:])<3:raise ValueError('historical search frozen')
    if not __debug__:raise RuntimeError('checks required')
    s=root/'results/02_saturation'/sid
    cfg=configs()
    cp=cfg['cpu_profiles'];name=cp['container']
    assert cp['order']==['cpu_015'] and cp['cpuset']=='2' and cp['period_us']==100000
    assert cp['quota_us']==dict(cpu_015=15000)
    assert cfg['coarse']==dict(capacity=10,workers=10,preheat_tps=300,preheat_seconds=30,targets=[300,200,100],no_progress_s=120,basis=cfg['coarse']['basis'],metric='all_business_tx_per_peer_elapsed_second',seconds=60,warmup=10,window=10,repeats=1,cooldown=5)
    assert cfg['criteria']==dict(rate_tolerance=.05,tracking_ratio=.95,delay_growth=.2,max_target=300)
    lock=(root/'runtime/search.lock').open('a+b')
    msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
    files=list((root/'configs/02_saturation/version3').glob('*.json'))+[root/'upstream/versions.json',root/'upstream/checksums.json',client/'package-lock.json',root/'configs/common/environment.json']
    hashes={p.name:sha(p) for p in files}
    ck=s/'checkpoint.json'
    if resume:
        state=load(ck)
        assert state['status'] in ['INTERRUPTED','COARSE_RUNNING','SWITCHING_CPU'] and state['hashes']==hashes
        assert all(sha(s/'config_snapshot'/p.name)==hashes[p.name] for p in files)
        if recover:
            assert state['status']=='INTERRUPTED' and not state['completed'] and state['profile']=='cpu_015'
            prev=s/state['inflight']
            assert prev.parent.parent.name=='warmup' and (prev/'ledger/post/peer1.json').exists()
            from controller.channel import run
            check=root/'artifacts/debug'/('recheck9a_'+str(time.time_ns()))
            run('status',check)
            assert load(check/'peer1.json')==load(prev/'ledger/post/peer1.json')
            assert not (s/'PAUSE').exists()
            safe()
            prior=prev.parents[2]
            new='batch_%03d'%(max(int(p.name[6:]) for p in prior.parent.glob('batch_*'))+1)
            for key in ['post_height','report','recovery_command']:state.pop(key,None)
            state.update(inflight=None,prior_attempt=str(prev.relative_to(s)),warm_batch=new)
        if state.get('inflight'):raise RuntimeError('inspect attempt before recovery, no automatic retry')
    else:
        assert s==next_search()
        s.mkdir()
        (s/'config_snapshot').mkdir()
        for p in files:shutil.copyfile(p,s/'config_snapshot'/p.name)
        save(s/'search_plan.json',cfg)
        save(s/'manifest.json',dict(start=now(),versions=load(root/'upstream/versions.json'),hashes=hashes,command='python -B main.py saturation --capacity 10 --start '+sid,docker=docker('info','--format','{{.ServerVersion}} {{.MemTotal}} {{.NCPU}}'),node=sp.check_output(['node','-v'],text=True).strip(),preflight='artifacts/debug/pre003'))
        state=dict(search=sid,stage='9A',hashes=hashes,profile='cpu_015',completed=[],status='COARSE_RUNNING',waiting=False)
        save(ck,state)
    b=None
    def update(status,**kw):
        state['completed_formal']=sum(r['kind']=='raw' for r in state['completed'])
        state.update(status=status,time=now(),**kw)
        save(ck,state)
        if b:save(b/'checkpoint.json',state)
        print(now(),status,state['profile'],state.get('next'),flush=True)
    try:
        generate()
        for path,h in load(root/'upstream/checksums.json').items():assert sha(root/'runtime/fabric-samples'/path)==h
        while True:
            profile=state['profile'];q=cp['quota_us'][profile]
            tag=sid+'_'+profile
            batch=state.get('warm_batch','batch_001') if profile=='cpu_015' else 'batch_001'
            if batch!='batch_001':tag+='_'+batch
            b=s/'01_coarse'/profile/batch
            rows=[r for r in state['completed'] if r['profile']==profile]
            fresh=not b.exists()
            if fresh:
                safe()
                b.mkdir(parents=True)
                (b/'logs').mkdir()
                shutil.copytree(s/'config_snapshot',b/'config_snapshot')
                save(b/'manifest.json',dict(**load(s/'manifest.json'),invocation=__import__('sys').argv,profile=profile,tag=tag,batch_start=now(),original=inspect(name),free_bytes=safe()))
                (b/'plan.csv').write_text('kind,target,seconds,condition\nwarmup,300,30,always\nraw,300,60,always\nraw,200,60,always\nraw,100,60,always\n')
                index(b,'COARSE_RUNNING')
            rt=root/'runtime'
            log=rt/(tag+'-initial.txt')
            if not log.exists():
                with (b/'logs/deploy.log').open('xb') as f:sp.run(['pwsh','-NoProfile','-File','infra/init-search.ps1',tag],stdout=f,stderr=sp.STDOUT,check=True)
            active=rt/'active-channel'
            assert load(active/'height1.json')==load(active/'height2.json') and load(active/'height1.json')['height']==7
            assert log.read_text().count('"0",0]')==20 and load(active/'global1.json')==load(root/'artifacts/setup/step3.json')['initial_state']
            for n,v in load(rt/'active-volumes.json')['volumes'].items():
                assert any(m.get('Name')==v['name']=='fcfresh_'+tag+'_'+n for m in json.loads(docker('inspect','fcfresh-'+n,'--format','{{json .Mounts}}')))
            for p in [log,rt/'active-volumes.json',active/'height1.json',active/'global1.json']:
                dest=b/'config_snapshot'/p.name
                if not dest.exists():shutil.copyfile(p,dest)
                assert sha(p)==sha(dest)
            before=inspect(name)
            if not (b/'logs/original.json').exists():save(b/'logs/original.json',before)
            docker('update','--cpuset-cpus','2','--cpu-period','100000','--cpu-quota',str(q),name)
            check=verify(name,q)
            assert check['host']['Memory']==before['Memory']
            if not rows:state['expected']=load(active/'height1.json')
            def recovered():
                evidence=[]
                for _ in range(5):
                    evidence.append(safe())
                    time.sleep(1)
                verify(name,q)
                with (b/'logs/recovery.jsonl').open('a') as stream:
                    print(json.dumps(dict(time=now(),free=evidence,expected=state['expected'])),file=stream)
            recovered()
            time.sleep(5)
            update('COARSE_RUNNING',cpu=check,reason=None,next=point(rows))
            while point(rows):
                kind,t,seconds=point(rows)
                if (s/'PAUSE').exists():raise RuntimeError('paused')
                path=b/kind/f'tps{t}'/'attempt_01'
                free=safe()
                path.mkdir(parents=True)
                update('COARSE_RUNNING',inflight=str(path.relative_to(s)),free_bytes=free)
                m,h=trial(path,dict(kind=kind,target=str(t),profile=profile,seconds=seconds,no_progress_s=cfg['coarse']['no_progress_s']),state['expected'],name,q)
                m['path']=path.relative_to(s).as_posix()
                rows.append(m);state['completed'].append(m)
                low,high=decision(rows,cfg['criteria'])
                print(m,flush=True)
                update('COARSE_RUNNING',inflight=None,expected=h,next=point(rows),low=low,high=high)
                if kind=='warmup' and m['status']=='EARLY_STOP_MEMORY':raise RuntimeError('short warmup')
                recovered()
                if point(rows):time.sleep(5)
            low,high=decision(rows,cfg['criteria'])
            status=next_action(profile,valid=True,candidate=high is not None)
            update(status,waiting=status=='WAITING_FOR_APPROVAL',next='stop',reason=[r['label'] for r in rows[1:]])
            index(b,'COMPLETED')
            return
    except BaseException as err:
        update('INTERRUPTED',reason=repr(err),next='inspect before recovery')
        if b and (b/'manifest.json').exists():index(b,'INTERRUPTED')
        raise
