"""Independent, paired Fabric trials of a temporary 30-transaction reserve."""

import argparse
import json
import os
import random
import re
import tempfile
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
            if folder.is_symlink() or folder.resolve().parent != RUNS:
                raise ValueError("Campaign outside the runs directory")
            yield folder, plan_for(scenario, rep, seed)


def archive_native(folder, plan, study=STUDY):
    """Under lab.exclusive(), preserve one interrupted batch and its native network.

    Results stay on their own filesystem. The deployment contains test identities
    and is kept in a separate, private directory that must never be published.
    """
    import native
    from audit import read, require
    require(lab.NATIVE_CONFIG and lab.LAB == lab.ROOT / ".native-lab" and
            lab.LAB.resolve() == lab.LAB, "Only a project-local native deployment can be archived")
    require(folder == folder.resolve() and folder.parent == RUNS and folder.is_dir() and
            lab.owner() == dict(native=True, folder=str(folder)), "Not the owner of this native network")
    require(read(folder / "plan.json") == plan and plan[0].get("study") == study, "Different study plan")
    require(not (folder / "heights.csv").exists(), "Refusing to archive a verified batch")
    require(not RUNS.is_relative_to(lab.LAB), "Results inside deployment")
    managed = lab.GENERATED | native.EXTRA | {"batch.json", "operation.lock"}
    require(all(p.name in managed and not p.is_symlink() for p in lab.LAB.iterdir()),
            "Unmanaged entry in the deployment")
    native.preflight()  # refuse a live peer, orderer, or busy listener
    archive = lab.ROOT / ".study-archive"
    require(not archive.is_symlink() and archive.resolve() == archive, "Refusing redirected archive")
    archive.mkdir(exist_ok=True, mode=0o700)
    require(archive.stat().st_uid == os.geteuid() and archive.stat().st_mode & 0o077 == 0, "Archive must be private")
    network = Path(tempfile.mkdtemp(prefix=folder.name+"-", dir=archive))
    results = RUNS / ("excluded-" + network.name)
    require(not results.exists() and not results.is_symlink(), "Result archive already exists")
    folder.rename(results)
    try:
        lab.LAB.rename(network / "deployment")
    except OSError:
        results.rename(folder)
        raise
    return results, network


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("plan", "run", "report", "archive"))
    parser.add_argument("label")
    parser.add_argument("--scenarios", nargs="+", choices=tuple(TRACES), default=list(TRACES))
    parser.add_argument("--reps", type=int, nargs="+", choices=REPS, default=list(REPS))
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--dest", type=Path)
    parser.add_argument("--keep-ledger", action="store_true")
    args = parser.parse_args()
    jobs = list(batches(args.label, args.scenarios, args.reps, args.seed))
    if args.keep_ledger and (len(jobs) != 1 or args.action != "run"):
        parser.error("--keep-ledger requires exactly one batch of a run")
    if args.action == "plan":
        print(json.dumps({p.name: schedule for p, schedule in jobs}, indent=2))
    elif args.action == "archive":
        if len(jobs) != 1 or not lab.NATIVE_CONFIG:
            parser.error("archive requires native mode, exactly one --scenarios and one --reps value")
        with lab.exclusive():
            results, network = archive_native(*jobs[0])
        print("Excluded results:", results)
        print("Private network archive (do not publish):", network)
        print("Run the original study command to repeat the entire batch.")
    elif args.action == "run":
        with lab.exclusive(), keep_awake():
            for folder, plan in jobs:
                print("Starting", folder.name, flush=True)
                execute_batch(folder, plan, [], keep=args.keep_ledger)
    else:
        from analyze_dynamic import combine
        dest = args.dest or RUNS / f"{args.label}-report"
        if dest.resolve().is_relative_to(lab.LAB.resolve()) or any(
                dest.resolve().is_relative_to(f.resolve()) or f.resolve().is_relative_to(dest.resolve())
                for f, _ in jobs):
            parser.error("Export to a separate directory outside the deployment and trial folders")
        combine(dest, [f for f, _ in jobs], args.seed, study=True)


if __name__ == "__main__":
    main()
