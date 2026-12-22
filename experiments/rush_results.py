"""Numerical extracts, replay and classroom rankings for the separate rush-01 study."""
import argparse
from collections import defaultdict
from pathlib import Path
import re

from audit import percentile, read, require
from clock_check import audit_clocks
from compare_study import table
from dynamic_stats import tables_for
from feedback import online_timeout
import replay_study as compact
from report import verified
from run import ROOT, RUNS, save, write_csv
from rush import jobs, plan_for, STUDY, SEED, POLICIES, REPS, CHALLENGE, SHORT

PUBLISHED = ROOT / "docs/results" / STUDY
ONLINE = ("Dual", "V1")
BUDGETS = (None, 150, 200, 300, 400)


def final_updates(records):
    """Last planned high-stage update per key. Retain failures, never substitute an older write."""
    selected = {}
    for w, seq, sent, _, _, _, _, height, index, _, _, commit, code in records:
        if 423 <= seq <= 432:
            key = w * 10 + seq % 10
            require(key not in selected, "Repeated final update")
            selected[key] = dict(key=key, seq=seq, sentFromEnd=sent-28000, block=height, index=index,
                                 code=code, validFromEnd=commit-28000 if code == 0 else None)
    require(set(selected) == set(range(100)), "Incomplete final updates")
    return [selected[key] for key in range(100)]


def ready_by(updates, ms):
    return sum(r["validFromEnd"] is not None and r["validFromEnd"] <= ms for r in updates)


def score(records, changes):
    """Fixed issued cohorts by per-worker ordinal. All deadlines use observed elapsed time."""
    low = [r for r in records if 9 <= r[1] <= 32]
    high = [r for r in records if 33 <= r[1] <= 432]
    require((len(low), len(high)) == (240, 4000), "Mismatched cohorts")
    times = [r[3]-r[2] for r in low if r[4]]

    def timely(rows):
        return sum(r[-1] == 0 and 0 <= r[-2]-r[2] <= 1000 for r in rows)

    a, b = timely(low), timely(high)
    stale = sum(r[-1] == 11 for r in high)
    missing = sum(r[-1] is None for r in high)
    late = sum(r[-1] == 0 and r[-2]-r[2] > 1000 for r in high)
    require(b + stale + missing + late == len(high), "Incomplete high-stage accounting")
    return dict(lowP95=percentile(times, 95), lowSuccess=len(times), lowOK=a, highOK=b, ok=a+b,
                highConflicts=stale, highMissing=missing, highLate=late,
                outside=sum(not 0 <= r[2] < 12000 for r in low) + sum(not 12000 <= r[2] < 28000 for r in high),
                firstSwitchMs=int(changes[0]["effectiveMs"])-12000 if changes else None)


def ranking(rows, budget, policies=POLICIES):
    result = []
    for name in policies:
        group = sorted((r for r in rows if r["policy"] == name), key=lambda r: r["rep"])
        require(tuple(r["rep"] for r in group) == REPS, "Missing or duplicate repetition")
        passes = sum(budget is None or (r["lowP95"] is not None and r["lowP95"] <= budget) for r in group)
        result.append(dict(budgetMs=budget, policy=name, passes=passes, eligible=passes >= 2,
                           ok=sum(r["ok"] for r in group), highOK=sum(r["highOK"] for r in group)))
    best = max((r["ok"] for r in result if r["eligible"]), default=None)
    for r in result:
        r["selected"] = r["eligible"] and r["ok"] == best
    return result


def threshold_ranges(rows, policies=POLICIES):
    """Exact ranges of integral ms budgets; qualification changes only at measured P95s."""
    thresholds = sorted({0} | {r["lowP95"] for r in rows if r["lowP95"] is not None})
    intervals = []
    for budget in thresholds:
        eligible = [r for r in ranking(rows, budget, policies) if r["eligible"]]
        fixed = [r for r in eligible if r["policy"] not in ONLINE]
        adaptive = [r for r in eligible if r["policy"] in ONLINE]
        def best(group):
            n = max((r["ok"] for r in group), default=None)
            return " ".join(r["policy"] for r in group if r["ok"] == n), n
        a, x = best(adaptive)
        b, y = best(fixed)
        gap = x-y if x is not None and y is not None else None
        if intervals and (intervals[-1]["dynamic"], intervals[-1]["fixed"]) == (a,b):
            continue
        if intervals:
            intervals[-1]["toMs"] = budget-1
        intervals.append(dict(fromMs=budget, toMs=None, dynamic=a, fixed=b,
                              dynamicOK=x, fixedOK=y, difference=gap))
    return intervals


def publish(label, dest, study=STUDY):
    """Re-audit with the raw workspace available, then retain only the selected fields."""
    dest = dest.resolve()
    require(not dest.exists() and not RUNS.is_relative_to(dest), "Choose a new report directory")
    batches, trials, heights, changes = {}, [], [], []
    paths = jobs(label, study=study)
    require(all(not dest.is_relative_to(p) for p, _ in paths), "Report must be outside raw batches")
    dest.mkdir(parents=True)
    for folder, plan in paths:
        require(read(folder/"plan.json") == plan, "Changed plan")
        info = read(folder/"manifest.json")
        batches[folder.name] = dict(plan=plan, **{k:info[k] for k in (
            "git", "sha256", "dirty", "backend", "clock", "fabric", "go", "python", "node", "binaries")})
        tables = tables_for(folder, verified(folder))
        group = [dict(batch=folder.name, **r) for r in tables["trials"]]
        trials.extend(group)
        for h in tables["heights"]:
            start = read(folder/h["label"]/"start.json")
            heights.append(dict(batch=folder.name, previousBlockHash=start["previousBlockHash"],
                                **{k:h[k] for k in ("label", "startHeight", "endHeight", "startBlockHash",
                                                   "endBlockHash", "count", "timeout", "stale")}))
        for e in tables["changes"]:
            begin = e["origin"] + 4000
            changes.append(dict(batch=folder.name, label=e["label"], count=e["count"], timeout=e["timeout"],
                                block=e["block"], decisionMs=e["decision"]-begin, effectiveMs=e["effective"]-begin))
        compact.export(dest/"records"/(folder.name+".csv.gz"), RUNS, group)
    save(dest/"environment.json", dict(seed=SEED + int(study == CHALLENGE), batches=batches))
    for name, data in (("trials", trials), ("heights", heights), ("changes", changes)):
        write_csv(dest/(name+".csv"), data)
    audit_clocks(dest, RUNS)
    for name, data in compute(dest, study).items():
        write_csv(dest/(name+".csv"), data)


def compute(directory, study=STUDY):
    policies = SHORT if study == CHALLENGE else POLICIES
    env = read(directory/"environment.json")
    batches = env["batches"]
    require(env["seed"] == SEED + int(study == CHALLENGE) and len(batches) == len(REPS), "Incomplete environment")
    trials = table(directory, "trials")
    heights = compact.index_heights(trials, table(directory, "heights"), batches)
    events = defaultdict(list)
    for e in table(directory, "changes"):
        events[e["batch"], e["label"]].append(e)
    scores, candidates, fingerprint = [], [], None
    for rep in REPS:
        plan = plan_for(rep, study)
        group = [r for r in trials if int(r["rep"]) == rep]
        require(len(group) == len(plan), "Missing trial")
        batch = group[0]["batch"]
        require(re.fullmatch(r"[A-Za-z0-9_-]+", batch), "Invalid record path")
        info = batches[batch]
        require(info["dirty"] is False and info["backend"] == "native" and info["plan"] == plan,
                "Unexpected environment or schedule")
        current = {k:info[k] for k in ("git", "sha256", "clock", "binaries")}
        require(fingerprint is None or current == fingerprint, "Environment changed")
        fingerprint = current
        latest, prev = {}, None
        path = directory/"records"/(batch+".csv.gz")
        for i, records in enumerate(compact.rows_from(path, len(plan), [4820]*len(plan))):
            trial, actual = plan[i], group[i]
            name = trial["policy"]
            label = f"{i+1:02d}-rush-{name}"
            require(actual["label"] == label and actual["batch"] == batch and int(actual["n"]) == 4820
                    and int(actual["unknown"]) == int(actual["other"]) == 0
                    and all(actual[k] == str(trial[k]) for k in ("seed","mode","scenario","policy","count","timeout")),
                    "Unexpected trial")
            h = heights[batch, label]
            require(h["stale"] == actual["mvcc"], "Conflicts differ")
            if prev:
                changed = any(h[k] != prev[k] for k in ("count","timeout"))
                require(int(h["startHeight"]) == int(prev["endHeight"]) + int(changed)
                        and h["previousBlockHash" if changed else "startBlockHash"] == prev["endBlockHash"],
                        "Ledger gap")
            switches = events.pop((batch,label), [])
            prev = dict(h)
            last = -4000
            for e in switches:
                decision = int(e["decisionMs"])
                count = int(e["count"])
                require(name in ONLINE and count in (10,20,30,40,50) and e["count"] != prev["count"]
                        and last+5000 <= decision < 30000 and decision <= int(e["effectiveMs"])
                        and e["timeout"] == online_timeout(name, count), "Unexpected switch")
                prev.update(count=e["count"], timeout=e["timeout"])
                last = decision
            compact.replay(actual, records, latest, h, switches, {}, 4820, 30)
            identity = dict(batch=batch, label=label, policy=name, rep=rep)
            updates = final_updates(records)
            candidates.extend(dict(**identity, **u) for u in updates)
            scores.append(dict(**identity, ready=ready_by(updates, 1000), **score(records, switches)))
    require(not events and len(scores) == len(trials) == len(REPS)*len(policies), "Unexpected records")
    return dict(scores=scores, candidates=candidates, ranges=threshold_ranges(scores, policies),
                choices=[r for b in BUDGETS for r in ranking(scores, b, policies)])


def check(directory=PUBLISHED, study=STUDY):
    data = compute(directory, study)
    for name, results in data.items():
        expected = [{k:"" if v is None else str(v) for k,v in r.items()} for r in results]
        require(table(directory, name) == expected, f"Changed {name}")
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--export", metavar="BATCH_PREFIX")
    parser.add_argument("--directory", type=Path)
    parser.add_argument("--challenge", action="store_true", help="Independent 20/50 ms timeout study")
    args = parser.parse_args()
    study = CHALLENGE if args.challenge else STUDY
    dest = args.directory or (PUBLISHED.parent / study)
    if args.export:
        publish(args.export, dest, study)
    results = check(dest, study)
    audit_clocks(dest)
    n = len(results["scores"])
    print(n, "rounds,", 4820*n, "issued,", 4240*n, "scored")
    for budget in BUDGETS:
        print(budget, [(r["policy"],r["ok"]) for r in results["choices"]
                       if r["budgetMs"] == budget and r["selected"]])
    for item in results["ranges"]:
        print(item)
