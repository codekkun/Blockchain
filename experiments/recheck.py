"""Repeat one W3/W4 pair on its own preloaded network, outside the main plan."""
import argparse
from pathlib import Path

from audit import read, require
from lab import exclusive
from run import RUNS, execute_batch, keep_awake, preload, trial_dir


def recheck(folder, rep, count, retry=False, keep=False):
    folder = folder.resolve()
    require(folder.parent == RUNS.resolve(), "Choose a campaign directly under runs")
    plan = read(folder / "plan.json")
    pair = [t for t in plan if t["rep"] == rep and t["count"] == count]
    require(len(pair) == 2 and {t["mode"] for t in pair} == {"W3", "W4"} and
            pair[0]["seed"] == pair[1]["seed"] and all(t["checkVersions"] for t in pair), "Invalid pair")
    for i, trial in enumerate(plan, 1):
        require((trial_dir(folder, i, trial) / "result.json").is_file(), "Finish the main campaign first")
    dest = folder / f"recheck-{rep}-{count}"
    require(dest.resolve().parent == folder, "Recheck outside campaign")
    seed = read(folder / "preload-W3/trial.json")["seed"]
    execute_batch(dest, pair, preload(seed), retry=retry, keep=keep, reference=folder)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("rep", type=int)
    parser.add_argument("count", type=int)
    parser.add_argument("--retry-incomplete", action="store_true")
    parser.add_argument("--keep-ledger", action="store_true")
    args = parser.parse_args()
    with exclusive(), keep_awake():
        recheck(args.folder, args.rep, args.count, args.retry_incomplete, args.keep_ledger)
