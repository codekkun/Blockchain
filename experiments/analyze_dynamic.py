"""Offline analysis for the paired W3 feedback experiment. No Docker access."""
import argparse
from bisect import bisect_right
from collections import defaultdict
import csv
import hashlib
import json
from pathlib import Path
from statistics import mean, median

from audit import percentile, read, records, require
from dynamic import plan_for
from dynamic_stats import tables_for
from report import verified
from run import HERE, save, write_csv


def windows(trial, origin):
    """Merge adjacent low intervals between bursts; keep warmup out of measured time."""
    require(trial["stages"][0] == [trial["warmup"], 100], "Invalid warmup")
    left = origin + trial["warmup"]*1000
    ranges = []
    for sec, rate in trial["stages"][1:]:
        right = left + sec*1000
        if ranges and ranges[-1][2] == rate:
            ranges[-1] = (ranges[-1][0], right, rate)
        else:
            ranges.append((left, right, rate))
        left = right
    return ranges


def load_clients(out):
    with (out / "joined.csv").open(encoding="utf8", newline="") as f:
        for r in csv.DictReader(f):
            yield (int(r["sent"]), int(r["final"]), int(r["commit"]) if r["commit"] else None,
                   r["result"], r["status"] == "success")


def score(clients, ranges):
    """Issue cohorts for outcomes and deadlines, wall-clock commit windows for throughput."""
    seconds = sum(b-a for a,b,_ in ranges)/1000
    start = [a for a,b,_ in ranges]

    def inside(t):
        i = bisect_right(start,t)-1
        return i >= 0 and t < ranges[i][1]

    cohort = [(s,f,c,r,ok) for s,f,c,r,ok in clients if inside(s)]
    latency = [f-s for s,f,c,r,ok in cohort if ok]
    valid = [c-s for s,f,c,r,ok in cohort if r == "valid"]
    require(all(d >= 0 for d in valid), "Clock mismatch")
    committed = [r for s,f,c,r,ok in clients if c is not None and inside(c)]
    result = dict(seconds=seconds, sent=len(cohort), sentTPS=len(cohort)/seconds,
                  blockTPS=len(committed)/seconds, validTPS=committed.count("valid")/seconds,
                  issuedValid=len(valid), issuedValidTPS=len(valid)/seconds,
                  issuedMVCC=sum(r=="mvcc" for s,f,c,r,ok in cohort),
                  issuedNotInBlock=sum(c is None for s,f,c,r,ok in cohort),
                  successful=len(latency), p95Ms=percentile(latency,95), commitP95Ms=percentile(valid,95))
    for ms in (500,1000,2000):
        n = sum(d <= ms for d in valid)
        result[f"valid{ms}"] = n
        result[f"good{ms}TPS"] = n/seconds
    return result


def exposure(initial, events, a, b):
    """Integrate the effective capacity over [a, b), including changes outside this phase."""
    current = initial
    left = a
    durations = {n: 0 for n in range(10,51,10)}
    for e in events:
        stamp = e["effective"]
        if stamp >= b:
            break
        if stamp > a:
            durations[current] += stamp-left
            left = stamp
        current = e["count"]
    durations[current] += b-left
    require(sum(durations.values()) == b-a and min(durations.values()) >= 0, "Capacity timing")
    return {f"cap{n}Sec": v/1000 for n,v in durations.items()}


def describe(out, row, batch):
    trial, origin = read(out/"trial.json"), read(out/"origin")
    clients = list(load_clients(out))
    samples = list(records(out / "resources.jsonl"))
    changes = read(out/"switches.json")
    spans = windows(trial, origin)
    begin, end = spans[0][0], spans[-1][1]
    identity = {k: row[k] for k in ("label", "scenario", "policy", "rep", "seed")}
    identity["batch"] = batch
    require(len(clients)==row["n"], "Incomplete transaction table")
    whole = score(clients, spans)
    for k in ("sentTPS", "blockTPS", "validTPS", "p95Ms", "seconds"):
        require(whole[k]==row[k], f"Window differs: {k}")
    detail = dict(row, **whole)
    detail.pop("rate")  # first stage is a warmup, not the load of a dynamic run
    detail["batch"] = batch
    detail["targetTPS"] = sum((b-a)*r for a,b,r in spans)/(end-begin)
    timeline = []
    for e in changes:
        timeline.append(dict(identity, count=e["count"], block=e["block"], decisionMs=e["decision"]-begin,
                             commandMs=e["command"]-begin, effectiveMs=e["effective"]-begin,
                             returnedMs=e["returned"]-begin, lagMs=e["effective"]-e["decision"]))
    segments, bins = [], []
    for i, (a,b,rate) in enumerate(spans):
        segment = score(clients, [(a,b,rate)])
        segment.update(exposure(trial["count"], changes, a, b))
        segment["endQ"] = sum(s < b <= f for s,f,c,r,ok in clients)
        segment["endLedgerQ"] = sum(c is not None and s < b <= c for s,f,c,r,ok in clients)
        # Time after this phase until the last ledger commit of its own send cohort.
        last = max((c for s,f,c,r,ok in clients if a <= s < b and c is not None), default=None)
        segment["tailMs"] = max(0,last-b) if last is not None else None
        segment["sendErrorPct"] = 100*abs(segment["sentTPS"]/rate-1)
        segments.append(dict(identity, segment=i+1, rate=rate, startSec=(a-begin)/1000,
                             endSec=(b-begin)/1000, **segment))
        if rate == 250:
            for left in range(a, b, 5000):
                right = min(b,left+5000)
                item = score(clients, [(left,right,rate)])
                item.update(exposure(trial["count"], changes, left, right))
                key = "ledger_blockchain_height"
                for peer in ("peer1", "peer2"):
                    item[peer+"PeakLagBlocks"] = max((int(max(0, s["orderer"][key]-s[peer][key]))
                                                      for s in samples if left <= s["time"] < right),
                                                     default=None)
                bins.append(dict(identity, segment=i+1, onsetSec=(left-a)/1000,
                                 startSec=(left-begin)/1000, **item))
    detail["maxPhaseSendErrorPct"] = max(s["sendErrorPct"] for s in segments)
    phases = []
    for rate,name in ((100,"low"),(250,"high")):
        part = [p for p in spans if p[2]==rate]
        phase = score(clients,part)
        timed = [s for s in segments if s["rate"]==rate]
        for count in range(10,51,10):
            key = f"cap{count}Sec"
            phase[key] = sum(s[key] for s in timed)
        phase["maxTailMs"] = max((t["tailMs"] for t in timed if t["tailMs"] is not None), default=None)
        phases.append(dict(identity, rate=rate, **phase))
        for k in ("validTPS","issuedValidTPS","good1000TPS","p95Ms","cap10Sec","cap50Sec","maxTailMs"):
            detail[name+k[0].upper()+k[1:]] = phase[k]
    for key in ("sent", "issuedValid", "issuedMVCC", "valid500", "valid1000", "valid2000"):
        require(sum(p[key] for p in phases) == detail[key], "Lost phase outcome")
    require(sum(b["issuedValid"] for b in bins) == phases[1]["issuedValid"], "Lost high interval")
    return detail, phases, segments, timeline, bins


STATS = ("sentTPS","blockTPS","validTPS","issuedValidTPS","good500TPS","good1000TPS","good2000TPS",
         "valid","validPct","mvccPct","notInBlock","failPct","timeoutPct","p95Ms","commitP95Ms",
         "peakQ","peakLagBlocks","drainMs","switches","lowP95Ms","highP95Ms","lowGood1000TPS",
         "highGood1000TPS","lowIssuedValidTPS","highIssuedValidTPS","lowCap10Sec","highCap50Sec",
         "highMaxTailMs")


def summaries(trials, target="V1"):
    groups, pairs = [], []
    policies, sets = defaultdict(list), defaultdict(dict)
    for r in trials:
        policies[r["scenario"],r["policy"]].append(r)
        key = (r["scenario"],r["rep"],r["seed"])
        require(r["policy"] not in sets[key], "Duplicate policy")
        sets[key][r["policy"]] = r
    for (name,policy), data in sorted(policies.items()):
        stats = dict(scenario=name,policy=policy,reps=len(data))
        for k in STATS:
            vals = [r[k] for r in data]
            stats[k+"Mean"] = mean(vals) if None not in vals else None
        for k in ("validTPS","good1000TPS","p95Ms"):
            values = [r[k] for r in data]
            for label,fn in (("Min",min),("Median",median),("Max",max)):
                stats[k+label] = fn(values) if None not in values else None
        for k in ("n","valid","mvcc","notInBlock","other","unknown","timeouts","valid1000"):
            stats[k+"Total"] = sum(r[k] for r in data)
        groups.append(stats)
    for (name,rep,seed), arms in sorted(sets.items()):
        if target not in arms:
            continue
        for policy, base in arms.items():
            if policy == target:
                continue
            row = dict(scenario=name,rep=rep,seed=seed,target=target,base=policy)
            for k in STATS:
                values = (arms[target][k],base[k])
                row[k+"Delta"] = values[0]-values[1] if None not in values else None
            pairs.append(row)
    return groups,pairs


def combine(dest, folders, seed=20261218, partial=False, study=False):
    from study import plan_for as study_plan
    trials, phases, segments, changes, heights, bins = [], [], [], [], [], []
    manifests, shared = {}, None
    for folder in folders:
        plan = read(folder/"plan.json")
        rep = plan[0]["rep"]
        expected = study_plan(plan[0]["scenario"], rep, seed) if study else plan_for(rep,seed)
        require(plan == expected, "Schedule differs")
        rows = verified(folder,partial)
        tables = tables_for(folder,rows,partial)
        heights.extend(tables.get("heights", []))
        info = read(folder/"manifest.json")
        hashes = {k:info["sha256"][k] for k in ("experiments/workload.js","experiments/pace.js",
                  ".deps/caliper/package-lock.json",".lab/builder/fedchain",".lab/builder/bin/run")}
        if rep:
            for f in ("feedback.py","dynamic.py","run.py"):
                hashes["experiments/"+f] = info["sha256"]["experiments/"+f]
            if study:
                require(info.get("dirty") is False, "Study source was modified")
                hashes["git"] = info["git"]
                for f in ("clock.js", "study.py", "network.sh", "native.py", "lab.py", "blocks.js"):
                    hashes["experiments/"+f] = info["sha256"]["experiments/"+f]
                for k in ("backend", "binaries", "node", "fabric", "clock"):
                    hashes[k] = info.get(k)
            require(shared in (None,hashes), "Different controller, workload or environment")
            shared = hashes
        require(folder.name not in manifests, "Duplicate batch name")
        manifests[folder.name] = {k:info[k] for k in ("created","git","docker","host","python","node","fabric","sha256",
                                     "dirty","backend","binaries","go","jq","clock","cpus") if k in info}
        manifests[folder.name]["plan"] = plan
        manifests[folder.name]["images"] = {r["Repository"]+":"+r["Tag"]:r["ID"]
                                            for r in json.loads(info["images"])}
        for row in rows:
            out = folder/row["label"]
            detail, parts, windows_, events, high = describe(out,row,folder.name)
            trials.append(detail)
            phases.extend(parts)
            segments.extend(windows_)
            changes.extend(events)
            bins.extend(high)
    groups,pairs = summaries(trials, "Grace-30" if study else "V1")
    dest.mkdir(exist_ok=True,parents=True)
    for key, rows in dict(trials=trials,groups=groups,pairs=pairs,phases=phases,segments=segments,
                          changes=changes,heights=heights,high_intervals=bins).items():
        if rows:
            write_csv(dest/(key+".csv"), [{k:round(v,5) if isinstance(v,float) else v for k,v in r.items()}
                                          for r in rows])
    scripts = ("analyze_dynamic.py","audit.py","feedback.py","report.py","dynamic_stats.py","versions.py")
    if study:
        scripts += ("study.py",)
    save(dest/"environment.json", dict(seed=seed,batches=manifests,
         analysisSha256={f:hashlib.sha256((HERE/f).read_bytes()).hexdigest() for f in scripts}))
    print(len(trials),"trials",len(pairs),"pairs",len(changes),"switches",
          sum(r["n"] for r in trials),"requests,",sum(r["unknown"] for r in trials),"unknown")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dest",type=Path)
    parser.add_argument("folders",nargs="+",type=Path)
    parser.add_argument("--seed",type=int,default=20261218)
    parser.add_argument("--partial",action="store_true")
    args = parser.parse_args()
    combine(args.dest,args.folders,args.seed,args.partial)
