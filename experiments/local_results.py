"""Publish/replay Local-Rate results using per-worker planned cohorts and actual deadlines."""
import argparse
import csv
from collections import Counter, defaultdict
import gzip
import io
import json
from pathlib import Path
from statistics import mean

from audit import percentile, read, records, require
from compare_study import table
from dynamic_stats import replay_batch
from local_rate import STUDY, replay_cuts, schedule, validate
import replay_study as compact
from report import verified
from run import ROOT, save, trial_dir
from rush_results import score as rush_score

PUBLISHED = ROOT / "docs/results" / STUDY


def tidy(row):
    return {k: round(v, 5) if isinstance(v, float) else v for k, v in row.items()}


def export(raw, dest, name=STUDY):
    """Re-audit from the original working directory, without access to the network."""
    dest.mkdir(parents=True, exist_ok=True)
    trials, heights, changes, machines = [], [], [], {}
    with (dest/"arrivals.jsonl.gz").open("wb") as fp, gzip.GzipFile(
            filename="", mode="wb", fileobj=fp, mtime=0) as gz:
        for i, trial in enumerate(schedule(), 1):
            folder = raw / f"{name}-{i:02d}"
            require(folder.resolve().parent == raw.resolve(), "Batch outside raw root")
            require(read(folder/"plan.json") == [trial], "Schedule mismatch")
            info = read(folder/"manifest.json")
            require(info["backend"] == "compose" and not info["dirty"], "Unfrozen study")
            out = trial_dir(folder, 1, trial)
            rows = verified(folder)
            validate(out, trial)
            h, = replay_batch(folder, rows)
            origin = h.pop("origin")
            begin = origin + trial["warmup"] * 1000
            heights.append(h)
            machines[folder.name] = {k:info[k] for k in
                ("backend","docker","git","dirty","host","node","python","created","sha256")}
            machines[folder.name]["orderer"] = read(out/"orderer.json")
            machines[folder.name]["images"] = {r["Repository"]+":"+r["Tag"]:r["ID"]
                                               for r in json.loads(info["images"])}
            row = dict(rows[0], batch=folder.name, trial=i, cutter=trial["cutter"])
            row.pop("rate")
            trials.append(tidy(row))
            for event in read(out/"switches.json"):
                changes.append(dict(trial=i, block=event["block"], count=event["count"], timeout=event["timeout"],
                                    **{k+"Ms":event[k]-begin for k in ("decision","command","effective","returned")}))
            if trial["cutter"] in ("idle","rate"):
                for c in records(out/"cuts.jsonl"):
                    c["at"] -= origin * 1_000_000
                    c["arrivals"] = [t - origin * 1_000_000 for t in c["arrivals"]]
                    gz.write((json.dumps(dict(trial=i, **c), separators=(",",":"))+"\n").encode("ascii"))
    save(dest/"environment.json", dict(plan=schedule(), batches=machines))
    for key, data in [("trials", trials), ("heights", heights), ("changes", changes)]:
        check_table(dest, key, data, True)
    compact.export(dest/"transactions.csv.gz", raw, trials)


def check_table(dest, name, rows, write):
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=rows[0], lineterminator="\n")
    writer.writeheader()
    writer.writerows(map(tidy, rows))
    path = dest/(name+".csv")
    if write:
        path.write_bytes(stream.getvalue().encode("utf8"))
    else:
        require(path.read_text(encoding="utf8") == stream.getvalue(), f"Changed table {name}")


def phases(trial):
    """(start/end ms, first/last per-worker sequence, input); merge adjacent low segments."""
    elapsed, last = 0, trial["warmup"]*trial["stages"][0][1]//10
    spans = []
    for sec, rate in trial["stages"][1:]:
        first, last = last+1, last+sec*rate//10
        left, elapsed = elapsed, elapsed+sec*1000
        if spans and spans[-1][4] == rate:
            left, _, first, _, _ = spans.pop()
        spans.append((left, elapsed, first, last, rate))
    if trial["scenario"] in ("sync","stagger"):
        spans[-1] = (12000, 28000, 33, 432, 250)  # exclude the two-second continuation
    return spans


def outcomes(data):
    success = [r[3]-r[2] for r in data if r[4]]
    valid = [r[-2]-r[2] for r in data if r[-1] == 0]
    confirmed = [r[3]-r[2] for r in data if r[-1] is not None and not r[5]]
    ok = sum(ms <= 1000 for ms in valid)
    stale = sum(r[-1] == 11 for r in data)
    missing = sum(r[-1] is None for r in data)
    require(len(valid)+stale+missing == len(data) and all(ms >= 0 for ms in valid), "Bad cohort")
    return dict(sent=len(data), success=len(success), p95=percentile(success,95),
                confirmed=len(confirmed), meanConfirmMs=mean(confirmed) if confirmed else None,
                valid=len(valid), mvcc=stale, missing=missing, late=len(valid)-ok, ok=ok,
                okPct=100*ok/len(data))


def gap_stats(times):
    gaps = [b-a for a,b in zip(times,times[1:])]
    return len(times), sum(g >= 15 for g in gaps), percentile(gaps, 95)


def sensitivity(i, trial, cuts):
    """Hold the observed ordering arrivals fixed. This is not a throughput simulation."""
    if trial["cutter"] != "rate":
        return []
    offset = trial["warmup"] * 1_000_000_000
    times = [x-offset for c in cuts for x in c["arrivals"]]
    result = []
    rules = [(w,120,80) for w in (100, 200, 250, 300, 400, 500, 1000)]
    # Exploratory threshold controls: >3 synchronous 10-request waves in 200 ms;
    # allow a steady 100 TPS stream to exit high mode.
    for window, up, down in rules + [(200,160,80), (200,120,110), (200,160,110)]:
        start = 0
        high = False
        edges = []
        for j,t in enumerate(times):
            while times[start] <= t-window*1_000_000:
                start += 1
            state = (j-start+1)*1000 >= window*(down if high else up)
            if state != high:
                high = state
                edges.append(t/1e6)
        intervals = list(zip(edges[::2], edges[1::2]+[float("inf")]))
        delays = []
        low_changes = high_changes = count = held = 0
        for left,right,_,_,rate in phases(trial):
            changes = sum(left <= x < right for x in edges)
            if rate != 250:
                low_changes += changes
                count += right-left
                held += sum(max(0, min(b,right)-max(a,left)) for a,b in intervals)
            else:
                high_changes += changes
                delay = next((max(left,a)-left for a,b in intervals
                              if min(b,right)-max(left,a) >= 1000), None)
                delays.append(delay)
        worst = max(delays) if None not in delays else None
        result.append(dict(trial=i,scenario=trial["scenario"],windowMs=window,upTPS=up,downTPS=down,lowChanges=low_changes,
                           highChanges=high_changes,lowTimeHighPct=100*held/count,
                           peaks=len(delays),stablePeaks=sum(d is not None for d in delays),
                           worstStableMs=worst))
    return result


def summarize(i, trial, data, cuts, switches):
    fields = dict(trial=i, scenario=trial["scenario"], policy=trial["policy"])
    sizes = Counter(r[7] for r in data if r[-1] is not None)
    commits = {r[7]:r[-2] for r in data if r[-1] is not None}
    sizes = dict(sorted(sizes.items()))
    states = []
    if trial["cutter"] in ("rate","idle"):
        states = replay_cuts(cuts, sizes, trial["cutter"])
    else:
        require(not cuts, "Spurious local cuts")
    offset = trial["warmup"] * 1000
    all_cuts = [dict(**fields, height=c["height"], count=len(c["arrivals"]), reason=c["reason"],
                     high=c["high"], firstMs=c["arrivals"][0]/1e6-offset, lastMs=c["arrivals"][-1]/1e6-offset,
                     cutMs=c["at"]/1e6-offset, commitMs=commits[c["height"]]) for c in cuts]
    detail = [dict(**fields, atMs=s["at"]/1e6-offset, high=s["high"], samples=s["samples"],
                   height=s["height"]) for s in states]
    arrivals = [ts/1e6-offset for c in cuts for ts in c["arrivals"]]
    segments, peaks, low, high = [], [], [], []
    for left, right, first, last, rate in phases(trial):
        rows = [r for r in data if first <= r[1] <= last]
        group = high if rate == 250 else low
        group.extend(rows)
        blocks = [sizes[h] for h, t in commits.items() if left <= t < right]
        local = [b for b in all_cuts if left <= b["cutMs"] < right]
        reasons = Counter(b["reason"] for b in local)
        sent_gaps = gap_stats(sorted(r[2] for r in data if left <= r[2] < right))
        entry_gaps = gap_stats([x for x in arrivals if left <= x < right]) if cuts else (None,)*3
        seconds = (right-left)/1000
        require(len(rows) == rate*seconds, "Phase quota mismatch")
        segments.append(dict(**fields, startMs=left, endMs=right, rate=rate, **outcomes(rows),
                             outside=sum(not left <= r[2] < right for r in rows),
                             sendWindowN=sent_gaps[0], sendGap15=sent_gaps[1], sendGapP95=sent_gaps[2],
                             entryWindowN=entry_gaps[0], entryGap15=entry_gaps[1], entryGapP95=entry_gaps[2],
                             blockTPS=sum(blocks)/seconds, blocks=len(blocks),
                             meanBlock=mean(blocks) if blocks else None, full50=blocks.count(50),
                             single=blocks.count(1), cuts=len(local) if cuts else None,
                             cutAvg=mean(b["count"] for b in local) if local else None,
                             cutSingle=sum(b["count"]==1 for b in local) if cuts else None,
                             **{"cut_"+k:reasons[k] if cuts else None
                                for k in ("max","bytes","timeout","local10","idle")}))
        if rate == 250:
            one = outcomes([r for r in rows if r[1] < first+25])
            five = outcomes([r for r in rows if r[1] < first+125])
            first_full = next((b for b in all_cuts if b["count"]==50 and left <= b["firstMs"] and
                               b["cutMs"] < right), None)
            promoted = next((s["atMs"]-left for s in detail if s["high"] and left <= s["atMs"] < right), None)
            first_commit = next((commits[h]-left for h in sizes if sizes[h]==50 and left <= commits[h] < right), None)
            effective = next((int(s["effectiveMs"])-left for s in switches
                              if int(s["count"])==50 and left <= int(s["effectiveMs"]) < right), None)
            peaks.append(dict(**fields, peak=len(peaks)+1, startMs=left, detectMs=promoted,
                              cut50Ms=first_full["cutMs"]-left if first_full else None,
                              commit50Ms=first_commit, config50Ms=effective,
                              first1OK=one["ok"], first5OK=five["ok"], first5MVCC=five["mvcc"],
                              first5Missing=five["missing"], first5Late=five["late"], **outcomes(rows)))
    a, b = outcomes(low), outcomes(high) if high else {}
    summary = dict(**fields, lowP95=a["p95"], lowSuccess=a["success"], lowN=a["sent"], lowOK=a["ok"],
                   highOK=b.get("ok"), highN=b.get("sent"), highPct=b.get("okPct"),
                   highP95=b.get("p95"), highMVCC=b.get("mvcc"), highMissing=b.get("missing"),
                   highLate=b.get("late"), ok=a["ok"]+b.get("ok",0), configBlocks=len(switches),
                   localChanges=len(states), blocks=len(sizes), minBlock=min(sizes.values()),
                   maxBlock=max(sizes.values()), avgBlock=mean(sizes.values()))
    if trial["scenario"] in ("sync","stagger"):
        old = rush_score(data, switches)
        for k in ("lowP95","lowSuccess","lowOK","highOK","highMissing","highLate","ok"):
            require(summary[k] == old[k], "Mismatch with rush-01 scoring")
    return summary, segments, peaks, all_cuts, detail


def verify(dest=PUBLISHED, write=False):
    plan = schedule()
    env = read(dest/"environment.json")
    trials = table(dest,"trials")
    require(env["plan"] == plan and len(trials) == len(plan), "Published schedule changed")
    boundary = compact.index_heights(trials, table(dest,"heights"), env["batches"])
    changes, traces = defaultdict(list), defaultdict(list)
    for c in table(dest, "changes"):
        changes[int(c["trial"])].append(c)
    with gzip.open(dest/"arrivals.jsonl.gz", "rt", encoding="ascii") as f:
        for line in f:
            c = json.loads(line)
            traces[c.pop("trial")].append(c)
    result = {name:[] for name in ("scores","segments","peaks","cuts","transitions","sensitivity")}
    hashes = defaultdict(set)
    quotas = [sum(sec*rate for sec,rate in t["stages"]) for t in plan]
    all_rows = compact.rows_from(dest/"transactions.csv.gz", len(plan), quotas)
    for i, data in enumerate(all_rows, 1):
        t, r = plan[i-1], trials[i-1]
        for k in ("scenario", "policy", "count", "timeout", "seed", "cutter", "mode"):
            require(str(t[k]) == r[k], f"Trial {i} differs: {k}")
        require(int(r["trial"]) == i and int(r["n"]) == len(data) and int(r["unknown"]) == 0,
                "Schedule or count mismatch")
        info = env["batches"][r["batch"]]
        require(info["orderer"]["mode"] == t["cutter"] and info["dirty"] is False, "Unverified runtime")
        hashes["official" if t["cutter"]=="official" else "custom"].add(info["orderer"]["binary"])
        events = changes.pop(i, [])
        require(not events or t["policy"] in ("Dual","V1"), "Unexpected runtime config")
        duration = sum(sec for sec,_ in t["stages"]) - t["warmup"]
        compact.replay(r, data, {}, boundary[r["batch"],r["label"]], events, {},
                       quota=len(data), duration=duration)
        trace = traces.pop(i, [])
        summary, segments, peaks, cuts, transitions = summarize(i, t, data, trace, events)
        result["sensitivity"].extend(sensitivity(i, t, trace))
        result["scores"].append(summary)
        result["segments"].extend(segments)
        result["peaks"].extend(peaks)
        result["cuts"].extend(cuts)
        result["transitions"].extend(transitions)
    require(not changes and not traces, "Events outside plan")
    require(len(hashes)==2 and all(len(v)==1 for v in hashes.values()) and
            hashes["official"] != hashes["custom"], "Build changed within comparison")
    for key, rows in result.items():
        check_table(dest, key, rows, write)
    print(f"Verified {len(trials)} trials, {sum(quotas)} requests, {len(result['cuts'])} local cuts")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dest", type=Path, default=PUBLISHED)
    parser.add_argument("--export", type=Path, help="Raw batches directory, only needed to regenerate the tables")
    parser.add_argument("--label", default=STUDY)
    args = parser.parse_args()
    if args.export:
        export(args.export, args.dest, args.label)
    verify(args.dest, write=bool(args.export))
