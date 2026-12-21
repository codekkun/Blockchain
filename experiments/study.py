"""Independent, paired Fabric trials of a temporary 30-transaction reserve."""

import argparse
import json
import random
import re
from pathlib import Path

import lab
from feedback import FIXED_CONFIG
from run import RUNS, execute_batch, keep_awake

STUDY = "reserve-01"
SEED = 20261221
POLICIES = ("Fixed-30", "Fixed-50", "Fixed-50-200ms", "Feedback", "V1", "Grace-30")
REPS = tuple(range(1, len(POLICIES) + 1))
WAVES = ((10, 100), (10, 250), (15, 100), (10, 250), (20, 100), (10, 250), (15, 100))
TRACES = {"plateau": ((15, 100), (30, 250), (45, 100)), "waves": WAVES, "stagger": WAVES}


def plan_for(scenario, rep, seed=SEED):
    """A six-treatment Williams design balances positions and immediate predecessors."""
    if scenario not in TRACES or rep not in REPS:
        raise ValueError("Invalid scenario or repetition")
    rng = random.Random(seed)
    arms = list(POLICIES)
    rng.shuffle(arms)
    # Only the phase changes in the staggered replay. Use the same payloads
    # and order as waves. Give the plateau a separate stream of payloads.
    payloads = rng.sample(range(2**31), 2 * len(REPS))
    paired = payloads[rep - 1 + (len(REPS) if scenario == "plateau" else 0)]
    plan = []
    for offset in (0, 1, 5, 2, 4, 3):
        name = arms[(offset + rep - 1) % len(arms)]
        count, timeout = FIXED_CONFIG.get(name, (10, "4s"))
        plan.append(dict(study=STUDY, mode="W3", policy=name, scenario=scenario, count=count,
                         timeout=timeout, rep=rep, seed=paired, warmup=10, checkVersions=True,
                         stagger=scenario == "stagger", stages=[[10, 100], *map(list, TRACES[scenario])]))
    return plan


def batches(label, scenarios, reps, seed):
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", label):
        raise ValueError("Use a simple batch prefix")
    if len(set(scenarios)) != len(scenarios) or len(set(reps)) != len(reps):
        raise ValueError("Specify each scenario and repetition once")
    for rep in reps:
        order = list(TRACES)
        # Cycle through all six orderings of the three scenarios.
        if rep > 3:
            order.reverse()
        k = (rep - 1) % 3
        for scenario in order[k:] + order[:k]:
            if scenario not in scenarios:
                continue
            folder = RUNS / f"{label}-{scenario}-r{rep}"
            if folder.resolve().parent != RUNS:
                raise ValueError("Campaign outside the runs directory")
            yield folder, plan_for(scenario, rep, seed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("plan", "run", "report"))
    parser.add_argument("label")
    parser.add_argument("--scenarios", nargs="+", choices=tuple(TRACES), default=list(TRACES))
    parser.add_argument("--reps", type=int, nargs="+", choices=REPS, default=list(REPS))
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--dest", type=Path)
    parser.add_argument("--retry-incomplete", action="store_true")
    parser.add_argument("--keep-ledger", action="store_true")
    args = parser.parse_args()
    jobs = list(batches(args.label, args.scenarios, args.reps, args.seed))
    if args.keep_ledger and (len(jobs) != 1 or args.action != "run"):
        parser.error("--keep-ledger requires exactly one batch of a run")
    if args.action == "plan":
        print(json.dumps({p.name: schedule for p, schedule in jobs}, indent=2))
    elif args.action == "run":
        with lab.exclusive(), keep_awake():
            for folder, plan in jobs:
                print("Starting", folder.name, flush=True)
                execute_batch(folder, plan, [], retry=args.retry_incomplete, keep=args.keep_ledger)
    else:
        from analyze_dynamic import combine
        dest = args.dest or RUNS / f"{args.label}-report"
        if dest.resolve().is_relative_to(lab.LAB.resolve()) or any(
                dest.resolve() == f.resolve() for f, _ in jobs):
            parser.error("Export to a separate directory outside the deployment and trial folders")
        combine(dest, [f for f, _ in jobs], args.seed, study=True)


if __name__ == "__main__":
    main()
