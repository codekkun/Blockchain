import time,json,datetime as dt,re,statistics,threading
from algorithms.interface import new_trial,decide
from controller.channel import run
def ms():return time.time_ns()//1000000

def capacity(p):
    values=json.loads(p.read_text())['channel_group']['groups']['Orderer']['values']
    assert values['BatchTimeout']['value']['timeout']=='4s'
    return values['BatchSize']['value']['max_message_count']

class Live(threading.Thread):
    def __init__(self,d,seconds,strategy):
        super().__init__()
        self.d=d
        self.out=d.parent/'controller'
        self.out.mkdir()
        self.end=threading.Event()
        self.error=None
        self.seconds=seconds
        self.size=capacity(d/'pre/before.json')
        self.policy=new_trial(strategy)
        assert self.policy and self.size==10
        self.changes=[]
    def run(self):
        try:self.observe()
        except BaseException as ex:
            self.error=ex
            (self.out/'error.txt').write_text(repr(ex))
    def observe(self):
        files={};sent={};done={};blocks={};exclude=set()
        d=self.d
        prev=None
        with (self.out/'decisions.jsonl').open('x') as log:
            while not self.end.wait(.05):
                starts=list(d.glob('start-*.txt'))
                if len(starts)!=10 or not (d/'peer.log').exists():continue
                start=min(int(p.read_text()) for p in starts)
                now=ms()
                if now>=start+self.seconds*1000 or (d/'stop-send').exists():break
                if now<start+2000 or (prev and now<prev+1000):continue
                for p in [*d.glob('tx-*'),d/'peer.log']:
                    if p not in files:files[p]=p.open('rb')
                    f=files[p]
                    while line:=f.readline():
                        if not line.endswith(b'\n'):
                            f.seek(-len(line),1);break
                        if p.name=='peer.log':
                            m=re.search(rb'(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d+) UTC .*?\[mychannel\] Committed block \[(\d+)\] with (\d+) transaction',line)
                            if m:
                                stamp,n,k=m.groups()
                                blocks[int(n)]=(round(dt.datetime.fromisoformat(stamp.decode()+'+00:00').timestamp()*1000),int(k))
                        else:
                            x=json.loads(line)
                            if len(x)==4:sent[x[0]]=x[1]
                            else:done[x[0]]=x[1:3]
                lower=now-2000
                if len(files)<11:continue
                lag=[t-sent[i] for i,(t,status) in done.items() if i in sent and lower<=t<now and status not in ('ERROR','TIMEOUT')]
                args=dict(current_tps=sum(lower<=t<now for t in sent.values())/2,
                    throughput=sum(k for n,(t,k) in blocks.items() if n not in exclude and lower<=t<now)/2,
                    latency=statistics.mean(lag)/1000 if lag else None,
                    pending_tx=sum(t<now and (i not in done or done[i][0]>=now) for i,t in sent.items()),current_size=self.size)
                proposed=decide(self.policy,**args)
                row=dict(ms=now,elapsed=now-start,interval=now-prev if prev else None,**args,output=proposed)
                print(json.dumps(row),file=log,flush=True)
                prev=now
                if proposed!=self.size:
                    path=self.out/f'change_{len(self.changes)+1:02}'
                    begin=ms()
                    run(proposed,path,live=True)
                    actual=capacity(path/'after.json')
                    n=int((path/'config_block').read_text())
                    assert actual==proposed
                    exclude.add(n)
                    self.changes.append(dict(begin=begin,readback=ms(),block=n,old=self.size,new=actual))
                    self.size=actual
                    (self.out/'changes.json').write_text(json.dumps(self.changes))
        for f in files.values():f.close()
