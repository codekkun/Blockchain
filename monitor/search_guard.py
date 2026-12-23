import json,re,time,csv,subprocess as sp
from monitor.orderer import sample,docker

def protect(samples,healthy,idle,limit):
    if not healthy:raise RuntimeError('node or monitor unavailable')
    if idle>=limit:raise RuntimeError('no new peer commits or unresolved ledger')
    if samples:
        if min(int(samples[-1][k]) for k in ('E_free_bytes','C_free_bytes'))<=10*2**30:raise RuntimeError('disk')
        if len(samples)>=5 and all(int(z['ram_bytes'])-int(z['used_bytes'])<250*2**20 for z in samples[-5:]):raise RuntimeError('memory')

def guard(proc,d,name,q,limit,since,collector):
    files={};sent=set();blocks={};last=time.monotonic()
    first=json.loads((d/'pre/peer1.json').read_text())['height']
    nodes=[name,'fcfresh-peer0.org1.example.com','fcfresh-peer0.org2.example.com']
    log=(d/'peer.log').open('xb')
    follow=sp.Popen(['docker','logs','-f','--since',since,nodes[1]],stdout=log,stderr=sp.STDOUT)
    try:
        with (d/'peer.log').open('rb') as peer,(d.parent/'monitoring/cpu.csv').open('x',newline='') as stream:
            writer=None
            while True:
                time.sleep(.9)
                a=sample(name,q)
                healthy=docker('inspect','--format','{{.State.Running}}',*nodes).split()==['true']*3
                for p in d.glob('tx-*.jsonl'):
                    if p not in files:files[p]=p.open('rb')
                    f=files[p]
                    while line:=f.readline():
                        if not line.endswith(b'\n'):
                            f.seek(-len(line),1);break
                        x=json.loads(line)
                        if len(x)==4:sent.add(x[0])
                while line:=peer.readline():
                    if not line.endswith(b'\n'):
                        peer.seek(-len(line),1);break
                    m=re.search(rb'\[mychannel\] Committed block \[(\d+)\] with (\d+) transaction',line)
                    if m:
                        n,k=map(int,m.groups())
                        if n>=first and n not in blocks and k:
                            blocks[n]=k;last=time.monotonic()
                a.update(sent=len(sent),peer_committed=sum(blocks.values()),idle_s=time.monotonic()-last)
                if writer is None:
                    writer=csv.DictWriter(stream,fieldnames=list(a));writer.writeheader()
                writer.writerow(a);stream.flush()
                with (d/'resources.csv').open() as f:samples=list(csv.DictReader(f))
                protect(samples,healthy and collector.poll() is None and follow.poll() is None,a['idle_s'],limit)
                if proc.poll() is not None and sent and sum(blocks.values())>=len(sent):break
    finally:
        follow.terminate();follow.wait(timeout=8);log.close()
        if proc.poll() is None:sp.run(['taskkill','/PID',str(proc.pid),'/T','/F'],check=True)
        for f in files.values():f.close()
