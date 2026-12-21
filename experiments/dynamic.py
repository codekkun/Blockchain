"""Run P1 feedback checks or the three independent P2 W3 batches."""
import argparse
import random
import re

from feedback import FIXED, ONLINE
from lab import exclusive
from run import RUNS, execute_batch, keep_awake

POLICIES = (*FIXED, *ONLINE)
TRACES = {
    "long": [[60, 100], [60, 250], [60, 100]],
    "burst": [[15, 100], [15, 250], [15, 100]] * 4,
    "probe": [[4, 100], [12, 250], [9, 100]],
}


def plan_for(rep, seed):
    rng = random.Random(seed)
    order = list(POLICIES)
    rng.shuffle(order)
    data = []
    if rep not in range(4):
        raise ValueError("Choose 0 for the probe or 1-3 for P2")
    for i in range(1, 4):
        for j, name in enumerate(("long", "burst") if i != 2 else ("burst", "long")):
            paired = rng.randrange(2**31)
            if i == rep:
                offset = (2*(i-1)+j) % 5
                arms = order[offset:]+order[:offset]
                data.extend((name, policy, paired) for policy in arms)
    if rep == 0:
        data = [("probe", policy, seed) for policy in ONLINE]
    warm = 5 if rep == 0 else 15
    return [dict(mode="W3", policy=p, scenario=name, count=FIXED.get(p, 10), timeout="4s",
                 rep=rep, seed=paired, warmup=warm, checkVersions=True,
                 stages=[[warm, 100], *TRACES[name]]) for name, p, paired in data]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("label")
    parser.add_argument("--seed", type=int, default=20261218)
    parser.add_argument("--reps", nargs="+", type=int, choices=range(4), required=True)
    parser.add_argument("--retry-incomplete", action="store_true")
    parser.add_argument("--keep-ledger", action="store_true", help="retain a single batch for inspection")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", args.label) or len(set(args.reps)) != len(args.reps):
        parser.error("Use a simple label and distinct batch indices")
    if args.keep_ledger and len(args.reps) != 1:
        parser.error("--keep-ledger requires a single repetition")
    with exclusive(), keep_awake():
        for rep in args.reps:
            folder = RUNS / f"{args.label}-r{rep}"
            if folder.resolve().parent != RUNS:
                raise ValueError("Invalid campaign directory")
            print("Starting", folder, flush=True)
            execute_batch(folder, plan_for(rep, args.seed), [], retry=args.retry_incomplete, keep=args.keep_ledger)
