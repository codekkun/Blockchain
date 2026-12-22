"""Local-Rate V2. Plan, replay and independently deployed paired batches."""
from argparse import ArgumentParser
from collections import Counter, deque
from contextlib import contextmanager
import os
import re
import statistics

from audit import read, records, require
from dynamic import TRACES
import lab
from local_rate import ORDERER, deployment
from run import ROOT, RUNS, execute_batch, keep_awake, trial_dir

STUDY = "local-rate-02"
PARAMS = ("WINDOW_MS", "UP_TPS", "DOWN_TPS", "TARGET_FILL_MS", "IDLE_MS",
          "SPARSE_IDLE_MS", "DOWN_WINDOWS")
ARMS = ["Fixed-50-50ms", "Rate-V1", "Fixed-30", "Rate-V2", "Fixed-50-200ms"]
TRACES_V2 = dict(align=[[5,100],[15,100]], sync=[[4,20],[12,20],[16,250],[2,250]],
                 stagger=[[4,20],[12,20],[16,250],[2,250]], burst=[[15,100],*TRACES["burst"]],
                 fall=[[5,250],[15,250],[15,100],[2,100]])
DEST = ROOT / "docs/results" / STUDY


def configuration(policy):
    if policy in ("Rate-V1","Rate-V2","Sparse-3"):
        v1 = policy == "Rate-V1"
        settings = (200,120,80,0,15,0,1) if v1 else (200,160,115,100,15,3 if policy=="Sparse-3" else 0,2)
        return 50,"200ms","rate" if v1 else "rate2",dict(zip(PARAMS, settings))
    count, timeout = {"Fixed-10":(10,"4s"),"Off-10":(10,"4s"),"Off-50":(50,"200ms"),
                      "Fixed-30":(30,"4s"),"Fixed-50-200ms":(50,"200ms"),
                      "Fixed-50-50ms":(50,"50ms")}[policy]
    return count,timeout,"off" if policy.startswith("Off") else "official",dict.fromkeys(PARAMS,0)


def trial(rep, scene, policy):
    count,timeout,mode,params = configuration(policy)
    stages = TRACES_V2[scene]
    return dict(study=STUDY,mode="W3",scenario=scene,rep=rep,policy=policy,count=count,timeout=timeout,
                stages=stages,warmup=stages[0][0],seed=29041000+rep*100+list(TRACES_V2).index(scene),
                cutter=mode,parameters=params,checkVersions=True,stagger=scene in ("stagger","fall"))


def batches():
    """One clean chain per arm/rep. Rotate positions, use common scenario order and independent seeds."""
    for rep in range(1,4):
        arms = [["Fixed-10","Fixed-50-200ms"],["Off-10","Off-50"]]
        for pair in arms[::1 if rep%2 else -1]:
            yield [trial(rep,"align",p) for p in pair[::1 if rep%2 else -1]]
    for rep in range(1,6):
        j = rep-1
        order = ARMS[j:]+ARMS[:j]
        order.insert((2*j+1)%6,"Sparse-3")
        tail = ["sync","burst","fall"]
        k = j%3
        for p in order:
            scenes = ["stagger"] if p=="Sparse-3" else ["stagger", *tail[k:], *tail[:k]]
            yield [trial(rep,s,p) for s in scenes]


@contextmanager
def settings(t):
    previous = {}
    for name,n in t["parameters"].items():
        key = "ADAPTIVE_"+name
        previous[key] = os.environ.get(key)
        os.environ[key] = str(n)
    try:
        with deployment(t["cutter"]):
            yield
    finally:
        for key,value in previous.items():
            if value is None:
                os.environ.pop(key,None)
            else:
                os.environ[key] = value


class Replay:
    """Independent Python model. Two FIFO windows instead of Go's bounded slice."""
    def __init__(self, params):
        self.w,self.up,self.down,self.fill,self.idle,self.sparse,self.windows = (params[k] for k in PARAMS)
        self.recent, self.previous = deque(), deque()
        self.high, self.singles, self.last = False,0,None
        self.transitions = []

    def step(self,t,pressure):
        require(self.last is None or t >= self.last, "Nonmonotonic arrival")
        if self.last is not None and t-self.last >= 2_000_000_000:
            self.singles = 0
        self.last = t
        ns = self.w*1_000_000
        self.recent.append(t)
        while self.recent and self.recent[0] <= t-ns:
            self.previous.append(self.recent.popleft())
        while self.previous and self.previous[0] <= t-2*ns:
            self.previous.popleft()
        n = len(self.recent)
        was = self.high
        if was:
            prev = len(self.previous) if self.windows==2 else 0
            self.high = max(n,prev)*1000 >= self.w*self.down
        else:
            self.high = n*1000 >= self.w*self.up
        if self.high != was:
            self.transitions.append((t,self.high))
        if self.high:
            if pressure >= 2 or not self.fill:
                return 50,0
            return min(50,max(20,(n*self.fill+self.w-1)//self.w)),0
        fast = self.sparse and self.singles >= 2 and n*1000 < self.w*40
        return 10, self.sparse if fast else self.idle

    def emit(self,n):
        self.singles = self.singles+1 if n==1 and not self.high else 0


def validate_cuts(cuts, sizes, params):
    controller = Replay(params)
    require([c["height"] for c in cuts] == sorted(sizes), "Cut heights differ from ledger")
    for c in cuts:
        n = sizes[c["height"]]
        reason = c["reason"]
        keys = ("arrivals","inflight","targets","delays")
        require(0<n<=50 and all(len(c[k])==n for k in keys), "Incomplete cut telemetry")
        for j,(arrival,flying,target,delay) in enumerate(zip(*(c[k] for k in keys)),1):
            require(flying >= 0 and controller.step(arrival,flying)==(target,delay), "Target differs")
            if j >= target:
                require(j==n, "Missed a local cut")
        require(controller.high == c["high"] and c["at"]>=arrival,"Invalid cut time or state")
        if reason=="idle":
            require(0<delay and n<target and c["at"]-arrival>=delay*1_000_000, "Unexpected idle")
        elif reason=="timeout":
            require(n<target, "Missed count cut")
        elif reason=="max":
            require(n==50, "Wrong maximum")
        elif reason in ("fill","local10"):
            require(target<=n<50 and (reason=="fill")==controller.high, "Wrong early cut")
        else:
            require(reason=="bytes","Unexpected cut")
        controller.emit(n)
    return controller.transitions


def validate_batch(folder, rows, partial=False):
    plan = read(folder/"plan.json")
    require(plan in list(batches()) and (partial or len(rows)==len(plan)), "Wrong batch")
    for row in rows:
        out = folder/row["label"]
        t = read(out/"trial.json")
        info = read(out/"orderer.json")
        require(info["mode"] == t["cutter"] and row["switches"]==0, "Unexpected deployment or switch")
        sizes = Counter()
        for r in records(out/"blocks.jsonl"):
            require(r["index"] or r["blockBytes"]>0, "Missing byte count")
            sizes[r["height"]]+=1
        cuts = list(records(out/"cuts.jsonl")) if (out/"cuts.jsonl").is_file() else []
        if t["cutter"] in ("rate","rate2"):
            validate_cuts(cuts,sizes,t["parameters"])
        else:
            require(not cuts,"Unexpected early cuts")


def simulate(arrivals,params):
    """Open loop only. No feedback from simulated blocks to the recorded arrivals."""
    c = Replay(params)
    pending, start, deadline = 0,0,None
    output = []
    for t in arrivals:
        if pending and t>=deadline:
            output.append((deadline,pending))
            c.emit(pending)
            pending = 0
        target,idle = c.step(t,0)  # pressure was not recorded in study 01
        if not pending:
            start = t
        pending += 1
        deadline = min(start+200_000_000,t+idle*1_000_000) if idle else start+200_000_000
        if pending >= target:
            output.append((t,pending))
            c.emit(pending)
            pending = 0
    if pending:
        output.append((deadline,pending))
    return c.transitions,output


def offline():
    from collections import defaultdict
    import gzip,json
    from local_results import PUBLISHED,phases
    source = read(PUBLISHED/"environment.json")["plan"]
    streams = defaultdict(list)
    with gzip.open(PUBLISHED/"arrivals.jsonl.gz","rt",encoding="ascii") as f:
        for line in f:
            cut = json.loads(line)
            if source[cut["trial"]-1]["policy"]=="Local-Rate":
                streams[cut["trial"]].extend(cut["arrivals"])
    rows = []
    for i,times in sorted(streams.items()):
        t = source[i-1]
        for name in ("Rate-V1","Single-200","Single-250","Rate-V2","Sparse-3"):
            cfg = configuration(name if not name.startswith("Single") else "Rate-V2")[-1]
            if name.startswith("Single"):
                cfg.update(WINDOW_MS=int(name[-3:]),DOWN_WINDOWS=1)
            edges,blocks = simulate(times,cfg)
            require(sum(n for _,n in blocks)==len(times), "Lost offline requests")
            low,high = [],[]
            flips = [0,0]
            for a,b,_,_,rate in phases(t):
                lo,hi = [(x+t["warmup"]*1000)*1_000_000 for x in (a,b)]
                flips[rate==250] += sum(lo<=at<hi for at,_ in edges)
                (high if rate==250 else low).extend(n for at,n in blocks if lo<=at<hi)
            rows.append(dict(scenario=t["scenario"],policy=name,lowChanges=flips[0],highChanges=flips[1],
                             lowBlocks=len(low),singleLow=low.count(1),highBlocks=len(high),
                             meanHigh=round(statistics.mean(high),3)))
    return rows


def campaign(name,first,last):
    require(re.fullmatch(r"[a-zA-Z0-9_-]+",name) and 1<=first<=last<=36,"Bad label or range")
    with lab.exclusive(), keep_awake():
        for j,plan in enumerate(batches(),1):
            if not first<=j<=last:
                continue
            folder = RUNS / f"{name}-{j:02d}"
            require(folder.resolve().parent == RUNS and not folder.is_symlink(),"Unsafe batch path")
            t = plan[0]
            print(f"START {j}/36 r{t['rep']} {t['policy']}",flush=True)
            with settings(t):
                execute_batch(folder,plan,[])
            print(f"FINISHED {j}/36",flush=True)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=("offline","plan","run"))
    parser.add_argument("label",nargs="?",default=STUDY)
    parser.add_argument("--first",type=int,default=1)
    parser.add_argument("--last",type=int,default=36)
    args = parser.parse_args()
    if args.action=="offline":
        from run import write_csv
        DEST.mkdir(exist_ok=True,parents=True)
        write_csv(DEST/"offline.csv",offline())
    elif args.action=="plan":
        import json
        print(json.dumps(list(batches()),indent=2))
    else:
        campaign(args.label,args.first,args.last)
