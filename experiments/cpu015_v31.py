"""Paired W1 measurements with a quota-limited Orderer and a separate pilot."""

import argparse
import json
from collections import Counter

import cpu015 as baseline
import lab
import run
from audit import read, records, require
from local_v21 import validate_cuts
from versions import boundaries

STUDY = "cpu015-02"
DEST = lab.ROOT / "docs/results" / STUDY
LOCAL = "Rate-V3.1-50"
EXTERNAL = "Policy-v1"
ARMS = ("Fixed-10", LOCAL, "Fixed-50", EXTERNAL)
RATES = (50, 100, 150, 175, 200, 250, 300)
DYNAMIC = [[20, 50], [20, 250], [20, 50]]


def trial(policy, rep, rate):
    t = next(g[0] for g in baseline.batches() if g[0]["policy"] == baseline.LOCAL)
    local = policy == LOCAL
    if local:
        t["parameters"].update(IDLE_MS=0, DOWN_WINDOWS=7)
    else:
        t["parameters"] = {}
    t.update(
        study=STUDY,
        policy=policy,
        rep=rep,
        seed=310000 + rep * 1000 + rate,
        cutter="rate31" if local else "official",
        count=50 if local or policy == "Fixed-50" else 10,
    )
    if rate > 0:
        t.update(scenario=f"T{rate:03}", stages=[[60 if rep else 30, rate]])
    elif rate < 0:
        t.update(scenario="rise-fall", stages=DYNAMIC)
    if rep or policy == EXTERNAL:
        t.update(recordInput=True, live=policy == EXTERNAL)
    return t


def batches():
    yield [trial(LOCAL, 0, r) for r in (0, 100, 300)]
    rates = [*RATES, -1]
    for rep in range(1, 4):
        order = ARMS[rep - 1 :] + ARMS[: rep - 1]
        seq = [rates, rates[::-1], rates[3:] + rates[:3]][rep - 1]
        for policy in order:
            yield [trial(policy, rep, r) for r in (0, *seq)]
    yield [trial(EXTERNAL, 0, 0), dict(trial(EXTERNAL, 0, -1), stages=[[10, 50], [10, 250], [10, 50]])]


def verify(out, t, origin, stop, events):
    require(any(t in group for group in batches()), "Changed W1 plan")
    if t.get("live"):
        import policy_observer

        policy_observer.verify(out, t, origin, events)
    else:
        require(not events, "Unexpected configuration update")


def tables(folder, rows, partial=False):
    plan = read(folder / "plan.json")
    require(plan in list(batches()) and (partial or len(rows) == len(plan)), "Wrong campaign")
    heights, scores, windows = [], [], []
    previous = None
    for row in sorted(rows, key=lambda r: r["label"]):
        out = folder / row["label"]
        t = read(out / "trial.json")
        require(read(out / "orderer.json")["mode"] == t["cutter"], "Orderer mismatch")
        h = boundaries(out, t, previous)
        switches = read(out / "switches.json")
        h["finalCount"] = switches[-1]["count"] if switches else t["count"]
        heights.append(h)
        previous = dict(h, count=h["finalCount"])
        tx = list(baseline.read_tx(out))
        sizes = Counter(x["height"] for x in tx if x["height"] >= 0)
        if t["cutter"] == "rate31":
            validate_cuts(list(records(out / "cuts.jsonl")), sizes, t)
        else:
            require(not (out / "cuts.jsonl").exists(), "Unexpected cuts")
        s, w = baseline.metrics(t, tx, baseline.samples(out), None)
        s["steady"] = (
            sum(x["committed"] for x in w[1:]) / (10 * (len(w) - 1))
            if len(w) > 1 and len(t["stages"]) == 1
            else None
        )
        scores.append(s)
        windows.extend(w)
        print(
            t["policy"], t["scenario"], "total", round(s["total"], 2), "delay", s["all_delay"], flush=True
        )
    classify_by_rate(scores)
    return {"trials": rows, "pairs": [], "heights": heights, "scores": scores, "windows": windows}


def classify_by_rate(scores):
    previous = None
    for s in sorted(scores, key=lambda r: r["target"]):
        if not s["scenario"].startswith("T"):
            continue
        growth = s["delay"] / previous - 1 if previous and s["delay"] is not None else None
        s["delay_growth"] = growth
        s["label"] = baseline.classify(
            s["actual"], s["target"], s["ratio"], growth, s["backlog"], s["missing"]
        )
        previous = s["delay"] if s["label"] != "INVALID" else None


def campaign(first, last):
    require(0 <= first <= last <= 13, "Bad batch range")
    with lab.exclusive(), run.keep_awake():
        for i, group in enumerate(batches()):
            if first <= i <= last:
                folder = run.RUNS / f"{STUDY}-{i:02}"
                require(
                    folder.resolve().parent == run.RUNS and not folder.is_symlink(), "Unsafe results path"
                )
                run.RUNS.mkdir(parents=True, exist_ok=True)
                baseline.disk(run.RUNS)
                require(baseline.memory() > 250 * 2**20, "Insufficient memory")
                label = f"{i}/12" if 1 <= i <= 12 else f"pilot-{i}"
                print(f"START {label} {group[0]['policy']}", flush=True)
                with baseline.deployment(group[0]):
                    run.execute_batch(folder, group, [])
                print(f"FINISHED {label}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("plan", "pilot", "external-pilot", "run"))
    parser.add_argument("--first", type=int, default=1)
    parser.add_argument("--last", type=int, default=12)
    args = parser.parse_args()
    if args.action == "plan":
        print(json.dumps(list(batches()), indent=2))
    elif args.action == "pilot":
        campaign(0, 0)
    elif args.action == "external-pilot":
        campaign(13, 13)
    else:
        require(1 <= args.first <= args.last <= 12, "Select formal batches 1-12")
        campaign(args.first, args.last)
