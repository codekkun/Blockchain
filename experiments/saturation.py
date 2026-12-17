"""Diagnose W4 capacity limits from send/commit timestamps. No client timeout is counted as a commit."""
import csv
from collections import defaultdict
from statistics import mean, median

from audit import audit, percentile, read, records, require
from versions import boundaries, check_version


def classify(sent, committed, changes, end_backlog, target, clean):
    """Diagnostic labels for 60 s windows. 'mixed' includes recovered stalls."""
    if not clean or abs(sent-target) > .05*target:
        return "review"
    if committed >= .95*sent and end_backlog <= sent:
        return "tracking"
    if (committed < .95*sent and end_backlog > sent and changes[-1] > 0
            and sum(v > 0 for v in changes) >= 3):
        return "backlogged"
    return "mixed"


def trace(out, row):
    trial = read(out / "trial.json")
    require(row["mode"] == "W4" and row["seconds"] == 60 and row["uniqueKeys"] == row["n"],
            "Expected a 60 second W4 window with distinct keys")
    begin = read(out / "origin") + trial["warmup"]*1000
    times = [begin+i*15000 for i in range(5)]
    with (out / "joined.csv").open(encoding="utf8", newline="") as f:
        clients = [(int(r["sent"]), int(r["commit"]), int(r["code"])) for r in csv.DictReader(f)
                   if r["commit"]]
    require(len(clients) == row["versionedReads"], "Incomplete join")
    require(all(t >= s for s, t, _ in clients), "Host/Peer clocks disagree")
    # Keep transactions sent during warmup. A commit after end belongs in the backlog.
    q = [sum(s < t <= c for s, c, _ in clients) for t in times]
    resources = list(records(out / "resources.jsonl"))
    key = "ledger_blockchain_height"
    windows = []
    for i, (left, right) in enumerate(zip(times, times[1:])):
        samples = [r for r in resources if left <= r["time"] < right]
        require(samples, "Missing height samples")
        lag = [max(0, int(s["orderer"][key]-min(s["peer1"][key], s["peer2"][key]))) for s in samples]
        sent = sum(left <= s < right for s, c, _ in clients)
        commits = sum(left <= c < right for s, c, _ in clients)
        valid = sum(left <= c < right and code == 0 for s, c, code in clients)
        require(q[i] + sent - commits == q[i+1], "Backlog conservation failed")
        latency = [c-s for s, c, code in clients if left <= s < right and code == 0]
        windows.append(dict(label=row["label"], rate=row["rate"], count=row["count"], rep=row["rep"],
                            segment=i+1, startSec=i*15, endSec=(i+1)*15,
                            sentInLedger=sent, committed=commits, blockTPS=commits/15, validTPS=valid/15,
                            startBacklog=q[i], endBacklog=q[i+1], growth=q[i+1]-q[i],
                            lastLagBlocks=lag[-1], peakLagBlocks=max(lag), commitP95Ms=percentile(latency, 95)))
    require(abs(sum(w["committed"] for w in windows)/60-row["blockTPS"]) < .00001,
            "Observation windows disagree with ledger rate")
    clean = row["valid"] == row["n"]
    state = classify(row["sentTPS"], row["blockTPS"], [w["growth"] for w in windows], q[-1], row["rate"], clean)
    latency = [c-s for s, c, code in clients if begin <= s < times[-1] and code == 0]
    data = dict(label=row["label"], rate=row["rate"], count=row["count"], rep=row["rep"],
                sentTPS=row["sentTPS"], blockTPS=row["blockTPS"], validTPS=row["validTPS"],
                commitPct=100*row["blockTPS"]/row["sentTPS"] if row["sentTPS"] else None,
                startBacklog=q[0], after15=q[1], after30=q[2], after45=q[3], endBacklog=q[-1],
                growthTPS=(q[-1]-q[0])/60, lastLagBlocks=windows[-1]["lastLagBlocks"],
                peakLagBlocks=row["peakLagBlocks"], commitP95Ms=percentile(latency,95),
                p95Ms=row["p95Ms"], drainMs=row["drainMs"], state=state)
    return data, windows


def summarize(rows):
    groups = defaultdict(list)
    for r in rows:
        groups[r["count"], r["rate"]].append(r)
    result = []
    for (count, rate), group in sorted(groups.items()):
        rates = [r["blockTPS"] for r in group]
        stats = dict(count=count, rate=rate, reps=len(group), blockTPSMin=min(rates),
                     blockTPSMedian=median(rates), blockTPSMax=max(rates))
        for key in ("sentTPS", "blockTPS", "validTPS", "commitPct", "startBacklog", "endBacklog",
                    "growthTPS", "peakLagBlocks", "commitP95Ms", "p95Ms", "drainMs"):
            values = [r[key] for r in group]
            stats[key+"Mean"] = mean(values) if None not in values else None
        for state in ("tracking", "mixed", "backlogged", "review"):
            stats[state] = sum(r["state"] == state for r in group)
        result.append(stats)
    return result


def analyze(folder, rows):
    traces, windows, heights = [], [], []
    start_file = folder / "initial-versions.json"
    latest = read(start_file) if start_file.exists() else {}
    latest = {k: tuple(v) for k, v in latest.items()}
    extra = {}
    setup = folder / "preload-W4"
    previous = None
    if setup.exists():
        trial = read(setup / "trial.json")
        require(trial.get("preload") and trial["mode"] == "W4", "Unexpected saturation setup")
        data = audit(setup)
        require(read(setup / "result.json") == data, "Preload changed")
        written = {t["org"]: (t["height"], t["index"]) for t in records(setup / "blocks.jsonl")
                   if t["code"] == 0}
        require(written == latest and len(written) == data["n"], "W4 initial versions differ from preload")
        previous = boundaries(setup, trial, None)
        extra["preload"] = [data]
    for row in rows:
        out = folder / row["label"]
        trial = read(out / "trial.json")
        height = boundaries(out, trial, heights[-1] if heights else previous)
        heights.append(height)
        require(height["endHeight"] - height["startHeight"] == row["blocks"], "Unexpected block count")
        for tx in records(out / "blocks.jsonl"):
            require(tx["readBlock"] is not None and tx["readBlock"] < height["startHeight"],
                    "Missing or reused W4 key")
            if not start_file.exists():
                latest.setdefault(tx["org"], (tx["readBlock"], tx["readIndex"]))
            check_version(tx, latest)
        point, stages = trace(out, row)
        traces.append(point)
        windows.extend(stages)
    return {"heights": heights, "backlog": traces, "segments": windows, "capacity": summarize(traces), **extra}
