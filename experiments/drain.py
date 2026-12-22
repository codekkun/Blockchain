"""Separate stopping-time control. Hold the 900 scored requests fixed across all eight arms."""
import argparse
from collections import Counter
from itertools import product
import json
from pathlib import Path
import random
import re
from statistics import mean, median

from audit import percentile, read, require
from compare_study import table
from dynamic_stats import replay_batch
import lab
import replay_study as compact
from report import verified
from run import ROOT, RUNS, execute_batch, keep_awake, save, write_csv
from study import archive_native

STUDY = "drain-01"
SEED = 20261222
REPS = tuple(range(1, 9))
PUBLISHED = ROOT / "docs/results" / STUDY
CONDITIONS = tuple(product((30, 50), ("4s", "200ms"), (0, 2)))


def plan_for(rep):
    require(rep in REPS, "Invalid repetition")
    arms = list(CONDITIONS)
    rng = random.Random(SEED)
    rng.shuffle(arms)
    paired = rng.sample(range(2**31), len(REPS))[rep-1]
    plan = []
    for offset in (0, 1, 7, 2, 6, 3, 5, 4):
        count, timeout, tail = arms[(offset+rep-1) % len(arms)]
        plan.append(dict(study=STUDY, rep=rep, seed=paired, mode="W3", count=count, timeout=timeout,
                         tail=tail, warmup=4, checkVersions=True, stages=[[13+tail, 100]]))
    return plan


def score(records, tail):
    """Sequences 1..40 warm up. Sequences 131..150 are never scored, even if sent early."""
    require(tail in (0, 2) and len(records) == 1300+tail*100, "Wrong tail quota")
    sizes = Counter(row[7] for row in records if row[7] is not None)
    seqs = set()
    values = Counter()
    delays, last_delays, last_sizes = [], [], []
    for worker, seq, sent, final, ok, timeout, mismatch, height, index, rb, ri, commit, code in records:
        require(0 <= worker < 10 and 1 <= seq <= 130+10*tail and (worker, seq) not in seqs, "Bad sequence")
        seqs.add((worker, seq))
        if not 41 <= seq <= 130:
            continue
        values["scored"] += 1
        values["outsideWindow"] += not 0 <= sent < 9000
        values["mvcc"] += code == 11
        values["notInBlock"] += code is None
        if code == 0:
            require(commit >= sent, "Commit before send")
            delay = commit-sent
            delays.append(delay)
            values["valid1000"] += delay <= 1000
            if seq == 130:
                last_delays.append(delay)
                last_sizes.append(sizes[height])
        else:
            require(code in (None, 11), "Unexpected outcome")
    require(values["scored"] == len(delays)+values["mvcc"]+values["notInBlock"] == 900,
            "Unaccounted observation")
    last_ok = sum(t <= 1000 for t in last_delays)
    return dict(scored=900, valid=len(delays), valid1000=values["valid1000"],
                first890OK=values["valid1000"]-last_ok, last10OK=last_ok,
                late=len(delays)-values["valid1000"], mvcc=values["mvcc"], notInBlock=values["notInBlock"],
                outsideWindow=values["outsideWindow"], commitP95Ms=percentile(delays, 95),
                last10Valid=len(last_delays), last10MedianMs=median(last_delays) if last_delays else None,
                last10MinBlockSize=min(last_sizes, default=None), last10MaxBlockSize=max(last_sizes, default=None))


def pair(rows):
    by_key = {(r["rep"], r["count"], r["timeout"], r["tail"]): r for r in rows}
    require(len(by_key) == len(rows), "Duplicated arm")
    result = []
    for (rep, count, timeout, tail), a in sorted(by_key.items()):
        if tail != 0 or (rep, count, timeout, 2) not in by_key:
            continue
        b = by_key[rep, count, timeout, 2]
        require(a["seed"] == b["seed"], "Pair seed mismatch")
        result.append(dict(rep=rep, count=count, timeout=timeout, seed=a["seed"],
                           stopOK=a["valid1000"], continueOK=b["valid1000"],
                           delta=b["valid1000"]-a["valid1000"],
                           first890Delta=b["first890OK"]-a["first890OK"],
                           last10Delta=b["last10OK"]-a["last10OK"]))
    return result


def detail(trial, label, records):
    return dict(label=label, **{k:trial[k] for k in ("rep", "count", "timeout", "tail", "seed")},
                **score(records, trial["tail"]))


def tables_for(folder, rows, partial=False):
    """Called by report.py before network cleanup."""
    plan = read(folder / "plan.json")
    require(plan == plan_for(plan[0]["rep"]), "Unexpected stopping study plan")
    require(partial or len(rows) == len(plan), "Incomplete stopping pairs")
    data = []
    for r in rows:
        out = folder / r["label"]
        order = int(r["label"][:2])
        trial = read(out / "trial.json")
        require(trial == plan[order-1] and r["switches"] == 0, "Wrong fixed control")
        data.append(detail(trial, out.name, [row[1:] for row in compact.extract(out, order)]))
    tables = dict(trials=rows, cohorts=data, pairs=pair(data))
    if not partial:
        require(len(tables["pairs"]) == 4, "Missing stop/continue pair")
        tables["heights"] = replay_batch(folder, rows)
    return tables


def publish(folders, dest):
    """Only copy explicitly selected manifest fields and derived numerical records."""
    require(not dest.resolve().is_relative_to(lab.LAB) and
            all(not p.is_relative_to(dest.resolve()) and not dest.resolve().is_relative_to(p) for p in folders),
            "Separate destination required")
    dest.mkdir(exist_ok=True, parents=True)
    env, trials, heights = {}, [], []
    for rep, folder in enumerate(folders, 1):
        plan = read(folder / "plan.json")
        require(plan == plan_for(rep), "Plan differs")
        manifest = read(folder / "manifest.json")
        require(manifest["dirty"] is False and manifest["backend"] == "native", "Use one committed Linux build")
        env[folder.name] = {k:manifest[k] for k in ("git", "sha256", "created", "dirty", "clock", "backend",
                             "binaries", "fabric", "python", "node", "go", "jq", "host", "cpus")}
        env[folder.name]["plan"] = plan
        tables = tables_for(folder, verified(folder))
        batch = [dict(batch=folder.name, tail=t["tail"], **r) for t, r in zip(plan, tables["trials"])]
        trials.extend(batch)
        for h in tables["heights"]:
            start = read(folder / h["label"] / "start.json")
            heights.append(dict(h, previousBlockHash=start["previousBlockHash"]))
        compact.export(dest / "records" / (folder.name + ".csv.gz"), RUNS, batch)
    save(dest / "environment.json", dict(seed=SEED, batches=env))
    write_csv(dest / "trials.csv", trials)
    write_csv(dest / "heights.csv", heights)
    for name, rows in compute(dest).items():
        write_csv(dest / (name + ".csv"), rows)

def compute(directory):
    root = read(directory / "environment.json")
    batches = root["batches"]
    require(root["seed"] == SEED and len(batches) == len(REPS), "Incomplete study")
    trials = table(directory, "trials")
    heights = table(directory, "heights")
    require(len(trials) == len(heights) == 64, "Unexpected trial count")
    labels = compact.index_heights(trials, heights, batches)
    fingerprint, scores = None, []
    for rep in REPS:
        group = [t for t in trials if int(t["rep"]) == rep]
        plan = plan_for(rep)
        require(len(group) == 8, "Missing condition")
        batch = group[0]["batch"]
        require(re.fullmatch(r"[A-Za-z0-9_-]+", batch), "Bad record path")
        info = batches[batch]
        require(not info["dirty"] and info["backend"] == "native" and info["plan"] == plan, "Study altered")
        current = {k:info[k] for k in ("git", "sha256", "clock", "binaries", "node", "python")}
        require(fingerprint is None or fingerprint == current, "Collection environment changed")
        fingerprint = current
        latest, previous = {}, None
        quotas = [1300+100*t["tail"] for t in plan]
        path = directory / "records" / (batch+".csv.gz")
        for i, rows in enumerate(compact.rows_from(path, 8, quotas)):
            t, r = plan[i], group[i]
            name = f"{i+1:02d}-W3-{t['count']}-100"
            require(r["label"] == name and r["batch"] == batch and int(r["n"]) == quotas[i] and
                    all(str(t[k]) == r[k] for k in ("mode", "seed", "count", "timeout", "tail")), "Order differs")
            require(int(r["switches"]) == int(r["unknown"]) == int(r["other"]) == 0, "Unresolved control")
            h = labels[batch, name]
            require(int(h["endHeight"]) - int(h["startHeight"]) == int(r["blocks"])
                    and h["stale"] == r["mvcc"], "Ledger count differs")
            if previous:
                changed = any(h[k] != previous[k] for k in ("count", "timeout"))
                require(int(h["startHeight"]) == int(previous["endHeight"]) + int(changed)
                        and h["previousBlockHash" if changed else "startBlockHash"] == previous["endBlockHash"],
                        "Gap in ledger")
            previous = h
            compact.replay(r, rows, latest, h, [], {}, quotas[i], 9+t["tail"])
            scores.append(dict(batch=batch, **detail(t, name, rows)))
    require(sum(r["scored"] for r in scores) == 57600, "Missing requests")
    groups = []
    for count, timeout, tail in CONDITIONS:
        cohort = [r for r in scores if (r["count"], r["timeout"], r["tail"]) == (count, timeout, tail)]
        require(len(cohort) == len(REPS), "Missing cohort")
        latencies = [r["last10MedianMs"] for r in cohort if r["last10MedianMs"] is not None]
        groups.append(dict(count=count, timeout=timeout, tail=tail, reps=len(cohort),
                           meanOK=mean(r["valid1000"] for r in cohort),
                           meanFirst890=mean(r["first890OK"] for r in cohort),
                           meanLast10=mean(r["last10OK"] for r in cohort),
                           medianLast10Ms=median(latencies) if latencies else None,
                           timedReps=len(latencies), outsideWindow=sum(r["outsideWindow"] for r in cohort)))
    return dict(cohorts=scores, pairs=pair(scores), groups=groups)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("plan", "run", "report", "archive", "check"))
    parser.add_argument("label", nargs="?", default=STUDY)
    parser.add_argument("--reps", type=int, nargs="+", choices=REPS, default=list(REPS))
    parser.add_argument("--dest", type=Path)
    args = parser.parse_args()
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", args.label) or len(set(args.reps)) != len(args.reps):
        parser.error("Use a simple name and distinct repetitions")
    jobs = [(RUNS / f"{args.label}-r{rep}", plan_for(rep)) for rep in args.reps]
    if any(f.is_symlink() or f.resolve().parent != RUNS for f, _ in jobs):
        parser.error("Unexpected location of results")
    if args.action == "plan":
        print(json.dumps({d.name:p for d,p in jobs}, indent=2))
    elif args.action == "run":
        if not lab.NATIVE_CONFIG:
            parser.error("Use bash experiments/linux.sh drain.py run NAME")
        with lab.exclusive(), keep_awake():
            for folder, plan in jobs:
                print("Starting", folder.name, flush=True)
                execute_batch(folder, plan, [])
    elif args.action == "archive":
        if not lab.NATIVE_CONFIG or len(jobs) != 1:
            parser.error("archive requires a single --reps number in native mode")
        with lab.exclusive():
            results, _ = archive_native(*jobs[0], study=STUDY)
        print("Excluded:", results.name, "- private network retained in .study-archive")
    elif args.action == "report":
        if tuple(args.reps) != REPS:
            parser.error("The public report requires all eight repetitions in order")
        publish([p for p, _ in jobs], args.dest or RUNS / (args.label+"-report"))
    else:
        directory = args.dest or PUBLISHED
        for name, rows in compute(directory).items():
            require(table(directory, name) ==
                    [{k: str(v) if v is not None else "" for k, v in row.items()} for row in rows],
                    f"{name} differs")
        print("Verified 64 trials, 89,600 requests and 57,600 scored outcomes")


if __name__ == "__main__":
    main()
