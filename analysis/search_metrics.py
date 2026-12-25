import csv,json,statistics as st
from pathlib import Path
root=Path(__file__).resolve().parents[1]
def load(p):return json.loads(p.read_text(encoding='utf8'))
def data(p):return list(csv.DictReader(p.open()))
def whole(start,last,n):
    assert last>start and n>0
    return n*1000/(last-start)

def duration(planned,start,event):
    if not event:return planned,'COMPLETE'
    elapsed=(event['stop_ms']-start)/1000
    assert elapsed>0
    return (elapsed,'EARLY_STOP_MEMORY') if elapsed<planned else (planned,'DRAIN_MEMORY')

def measure(d,seconds):
    windows=[]
    r=load(d.parent/'run.json');a=load(d/'summary.json')
    target=int(r['target'])
    meta=dict(target=target,profile=r['profile'],kind=r['kind'],attempt=d.parent.name)
    start=a['first_ms']
    planned=seconds
    event=load(d/'memory.json') if (d/'memory.json').exists() else None
    seconds,status=duration(planned,start,event)
    rows=data(d/'transactions.csv')
    tx=[(int(x['sent_ms'])-start,int(x['end_ms'])-start if x['end_ms'] else 10**12,int(x['commit_ms'])-start,x['status'] not in ('ERROR','TIMEOUT','MISSING'),x['validation']) for x in rows]
    end=max(seconds*1000,max(max(t[0],t[2],t[1] if t[1]<10**12 else 0) for t in tx)+1)
    def metric(label,l,h):
        n=sum(l<=t[0]<h for t in tx)
        codes=[t[4] for t in tx if l<=t[2]<h]
        lag=[t[1]-t[0] for t in tx if t[3] and l<=t[1]<h]
        duration=(h-l)/1000
        pending=sum(t[0]<h<=t[1] for t in tx)
        m=dict(**meta,phase=label,start_ms=start+l,seconds=duration,sent=n,actual=n/duration if duration else None,blocks_tx=len(codes),total=len(codes)/duration if duration else None,valid=codes.count('VALID')/duration if duration else None,mvcc=codes.count('MVCC_READ_CONFLICT')/len(codes) if codes else None,confirmed=len(lag),delay=st.mean(lag)/1000 if lag else None,pending=pending)
        windows.append(m);return m

    cpu=data(d.parent/'monitoring/cpu.csv')
    res=data(d/'resources.csv')
    def stamp(x):return int(x['epoch_ms'])
    assert len(cpu)>2 and max(stamp(y)-stamp(x) for x,y in zip(cpu,cpu[1:]))<15000
    assert stamp(cpu[0])<=start and stamp(cpu[-1])>=start+seconds*1000
    def observed(m):
        l=m['start_ms'];h=l+m['seconds']*1000
        x,y=[min(cpu,key=lambda a:abs(stamp(a)-t)) for t in (l,h)]
        span=stamp(y)-stamp(x)
        def delta(k):return int(y[k])-int(x[k])
        m.update(sample_ms=span,cores=delta('usage_usec')/span/1000,periods=delta('nr_periods'),throttled=delta('nr_throttled'),throttle_s=delta('throttled_usec')/1e6,free_mib=min((int(z['ram_bytes'])-int(z['used_bytes']))/2**20 for z in res if l<=stamp(z)<h))
        return m
    w=[observed(metric(str(i),i*10000,(i+1)*10000)) for i in range(int(seconds//10))]
    m=metric('steady',min(10000,seconds*1000),seconds*1000)
    if seconds>12:observed(m)
    if seconds%10:w.append(metric('partial',int(seconds//10)*10000,seconds*1000))
    drain=metric('drain',seconds*1000,end)
    full=metric('full',0,end)
    assert full['blocks_tx']==a['sent']==full['sent'] and full['confirmed']==a['confirmed']
    p=[z['pending'] for z in (w if r['kind']=='fine' else w[1:])]
    final=max(x[2] for x in tx)
    last=max(x[0] for x in tx)
    total=whole(start,start+final,len(tx))
    actual=sum(0<=x[0]<seconds*1000 for x in tx)/seconds
    count=peak=0
    for _,delta in sorted([(x[0],1) for x in tx]+[(x[1],-1) for x in tx]):
        count+=delta;peak=max(peak,count)
    for lo in range(round(seconds*1000),round(end)-10000+1,10000):
        observed(metric('drain_window',lo,lo+10000))
    result=observed(dict(start_ms=start,seconds=final/1000))
    result.update(status=status,memory=event,planned_s=planned,client_missing=a['pending'],min_free_mib=min((int(z['ram_bytes'])-int(z['used_bytes']))/2**20 for z in res),**meta,actual=actual,total=total,ratio=total/actual if actual else None,
        steady=m['total'],steady_input=m['actual'],delay=m['delay'],confirmed=m['confirmed'],
        all_delay=full['delay'],all_confirmed=full['confirmed'],pending=m['pending'],peak=peak,
        pending_series='/'.join(map(str,p)),backlog=any(x<y<z<=p[-1] for x,y,z in zip(p,p[1:],p[2:])),
        sent_all=len(tx),sent_in=round(actual*seconds),tail=len(tx)-round(actual*seconds),
        committed=full['blocks_tx'],send_s=seconds,last_send_ms=start+last,last_commit_ms=start+final,
        drain_s=max(0,final-seconds*1000)/1000,after_last_send_s=max(0,final-last)/1000,
        early_ms=max(0,seconds*1000-final),coverage=a['confirmed']/len(tx),timeout=a['timeout'],
        missing_receipts=len(tx)-a['confirmed'],uncommitted=0,unresolved=0,
        valid=a['validation'].get('VALID',0)*1000/final,mvcc=full['mvcc'],
        endorsement=a['validation'].get('ENDORSEMENT_POLICY_FAILURE',0),
        host_cpu=st.mean(float(x['host_cpu_pct']) for x in res),input_ok=abs(actual-target)<=target*.05)
    with (d.parent/'monitoring/windows.csv').open('x',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=list(dict.fromkeys(k for z in windows for k in z)))
        writer.writeheader();writer.writerows(windows)
    return result
