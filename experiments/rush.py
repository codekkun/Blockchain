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
CHALLENGE = "short-01"
SHORT = ("Fixed-50-20ms", "Fixed-50-50ms", "Dual")
SEED = 20261223
REPS = (1, 2, 3)
POLICIES = ("Fixed-10", "Fixed-20", "Fixed-30", "Fixed-50", "Fixed-50-200ms",
            "Fixed-50-100ms", "V1", "Dual")
# The final two seconds keep the last measured requests from being artificially stranded.
STAGES = ((4, 20), (12, 20), (16, 250), (2, 250))


def plan_for(rep, study=STUDY):
    require(study in (STUDY, CHALLENGE), "Unknown rush study")
    require(rep in REPS, "Unexpected repetition")
    arms = list(SHORT if study == CHALLENGE else POLICIES)
    rng = random.Random(SEED + int(study == CHALLENGE))
    rng.shuffle(arms)
    # Reverse the first order, then rotate by half the field for a third run.
    if study == CHALLENGE:
        # Each policy occupies each position once across the three fresh networks.
        start = rep-1
        arms = arms[start:] + arms[:start]
    elif rep == 2:
        arms.reverse()
    elif rep == 3:
        arms = arms[4:] + arms[:4]
    seed = rng.sample(range(2**31), len(REPS))[rep-1]
    plan = []
    for name in arms:
        count, timeout = FIXED_CONFIG.get(name, (10, online_timeout(name, 10)))
        plan.append(dict(study=study, mode="W3", scenario="rush", policy=name, count=count,
                         timeout=timeout, rep=rep, seed=seed, warmup=4, checkVersions=True,
                         stages=list(map(list, STAGES))))
    return plan


def jobs(label, reps=REPS, study=STUDY):
    require(re.fullmatch(r"[A-Za-z0-9_-]+", label) and len(set(reps)) == len(reps), "Bad campaign")
    paths = [(RUNS / f"{label}-r{rep}", plan_for(rep, study)) for rep in reps]
    require(all(not p.is_symlink() and p.resolve().parent == RUNS for p, _ in paths), "Unsafe run path")
    return paths


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("plan", "run", "archive"))
    parser.add_argument("label")
    parser.add_argument("--reps", nargs="+", type=int, choices=REPS, default=REPS)
    parser.add_argument("--challenge", action="store_true", help="Independent short timeout comparison")
    args = parser.parse_args()
    study = CHALLENGE if args.challenge else STUDY
    work = jobs(args.label, args.reps, study)
    if args.action == "plan":
        print(json.dumps({p.name: plan for p, plan in work}, indent=2))
        return
    require(lab.NATIVE_CONFIG, "Run via bash experiments/linux.sh rush.py")
    with lab.exclusive(), keep_awake():
        if args.action == "archive":
            require(len(work) == 1, "Select one interrupted batch with --reps")
            results, _ = archive_native(*work[0], study=study)
            print("Excluded:", results.name)
            return
        for folder, plan in work:
            print("Starting", folder.name, flush=True)
            execute_batch(folder, plan, [])


if __name__ == "__main__":
    main()
