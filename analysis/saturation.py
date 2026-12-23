import csv,json,statistics as st
from pathlib import Path
root=Path(__file__).resolve().parents[1]
b=root/'results/02_saturation/02_coarse/batch_001'
def load(p):return json.loads(p.read_text(encoding='utf8'))
def data(p):return list(csv.DictReader(p.open()))
def write(name,rows):
    with (b/'tables'/name).open('w',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]))
        w.writeheader();w.writerows(rows)
rounds=[];windows=[]
for key in load(b/'checkpoint.json')['done']:
    d,=[p.parent for p in (b/'raw'/key).glob('attempt_*/run.json') if load(p)['status']=='complete']
    r=load(d/'run.json');a=load(d/'summary.json')
    target=int(r['target'])
    meta=dict(target=target,repeat=r['repeat'],attempt=d.name)
    start=a['first_ms']
    rows=data(d/'transactions.csv')
    tx=[(int(x['sent_ms'])-start,int(x['end_ms'])-start,int(x['commit_ms'])-start,x['status'] not in ('ERROR','TIMEOUT'),x['validation']) for x in rows]
    end=max(60000,max(max(t[:3]) for t in tx)+1)
    def metric(label,l,h):
        n=sum(l<=t[0]<h for t in tx)
        codes=[t[4] for t in tx if l<=t[2]<h]
        lag=[t[1]-t[0] for t in tx if t[3] and l<=t[1]<h]
        duration=(h-l)/1000
        pending=sum(t[0]<h<=t[1] for t in tx)
        m=dict(**meta,phase=label,start_ms=start+l,seconds=duration,sent=n,actual=n/duration if duration else None,blocks_tx=len(codes),total=len(codes)/duration if duration else None,valid=codes.count('VALID')/duration if duration else None,mvcc=codes.count('MVCC_READ_CONFLICT')/len(codes) if codes else None,confirmed=len(lag),delay=st.mean(lag)/1000 if lag else None,pending=pending)
        windows.append(m);return m
    w=[metric('warmup' if not i else str(i),i*10000,(i+1)*10000) for i in range(6)]
    steady=metric('steady',10000,60000)
    whole=metric('send',0,60000)
    drain=metric('drain',60000,end)
    full=metric('full',0,end)
    assert full['blocks_tx']==full['sent']==a['sent'] and full['confirmed']==a['confirmed']
    p=[m['pending'] for m in w[1:]]
    resources=data(d/'resources.csv')
    rounds.append(dict(**meta,actual=whole['actual'],steady_input=steady['actual'],total=steady['total'],delay=steady['delay'],samples=steady['confirmed'],pending=p[-1],rising=int(any(x<y<z for x,y,z in zip(p,p[1:],p[2:]))),valid=steady['valid'],mvcc=full['mvcc'],coverage=full['confirmed']/full['sent'],timeouts=a['timeout'],drain_s=drain['seconds'],cpu=st.mean(float(x['host_cpu_pct']) for x in resources),ram_gib=max(int(x['used_bytes']) for x in resources)/2**30))
if rounds:
    write('rounds.csv',rounds);write('windows.csv',windows)
    groups={}
    for r in rounds:groups.setdefault(r['target'],[]).append(r)
    summary=[]
    for t,g in groups.items():
        s=dict(target=t,n=len(g),**{k:st.mean(r[k] for r in g) for k in list(g[0])[3:]})
        s.update(min_total=min(r['total'] for r in g),max_total=max(r['total'] for r in g))
        summary.append(s)
        print(t,len(g),*[round(s[k],3) for k in ('actual','total','delay','pending','rising','coverage')])
    write('summary.csv',summary)
