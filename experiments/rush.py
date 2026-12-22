"""Classroom study: a quiet registration service followed by a sustained rush."""
import argparse
import json
import random
import re

import lab
from audit import require
from feedback import FIXED_CONFIG, online_timeout
from run import RUNS, execute_batch, keep_awake
from study import archive_native

STUDY = "rush-01"
SEED = 20261223
REPS = (1, 2, 3)
POLICIES = ("Fixed-10", "Fixed-20", "Fixed-30", "Fixed-50", "Fixed-50-200ms",
            "Fixed-50-100ms", "V1", "Dual")
# The final two seconds keep the last measured requests from being artificially stranded.
STAGES = ((4, 20), (12, 20), (16, 250), (2, 250))


def plan_for(rep):
    require(rep in REPS, "Unexpected repetition")
    arms = list(POLICIES)
    rng = random.Random(SEED)
    rng.shuffle(arms)
    # Reverse the first order, then rotate by half the field for a third run.
    if rep == 2:
        arms.reverse()
    if rep == 3:
        arms = arms[4:] + arms[:4]
    seed = rng.sample(range(2**31), len(REPS))[rep-1]
    plan = []
    for name in arms:
        count, timeout = FIXED_CONFIG.get(name, (10, online_timeout(name, 10)))
        plan.append(dict(study=STUDY, mode="W3", scenario="rush", policy=name, count=count,
                         timeout=timeout, rep=rep, seed=seed, warmup=4, checkVersions=True,
                         stages=list(map(list, STAGES))))
    return plan


def jobs(label, reps=REPS):
    require(re.fullmatch(r"[A-Za-z0-9_-]+", label) and len(set(reps)) == len(reps), "Bad campaign")
    paths = [(RUNS / f"{label}-r{rep}", plan_for(rep)) for rep in reps]
    require(all(not p.is_symlink() and p.resolve().parent == RUNS for p, _ in paths), "Unsafe run path")
    return paths


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("plan", "run", "archive"))
    parser.add_argument("label")
    parser.add_argument("--reps", nargs="+", type=int, choices=REPS, default=REPS)
    args = parser.parse_args()
    work = jobs(args.label, args.reps)
    if args.action == "plan":
        print(json.dumps({p.name: plan for p, plan in work}, indent=2))
        return
    require(lab.NATIVE_CONFIG, "Run via bash experiments/linux.sh rush.py")
    with lab.exclusive(), keep_awake():
        if args.action == "archive":
            require(len(work) == 1, "Select one interrupted batch with --reps")
            results, _ = archive_native(*work[0], study=STUDY)
            print("Excluded:", results.name)
            return
        for folder, plan in work:
            print("Starting", folder.name, flush=True)
            execute_batch(folder, plan, [])


if __name__ == "__main__":
    main()
