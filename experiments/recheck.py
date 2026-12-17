"""Repeat one already measured W3/W4 pair on the same deployed network, outside the main plan."""
import argparse
from pathlib import Path

from audit import read, require
from lab import batch, exclusive, status
from report import paired, verified
from run import RUNS, archive_incomplete, keep_awake, manifest, run, save, trial_dir, write_csv
from versions import boundaries


def recheck(folder, rep, count):
    folder = folder.resolve()
    require(folder.parent == RUNS.resolve(), "Choose a campaign directly under runs")
    plan = read(folder / "plan.json")
    pair = [t for t in plan if t["rep"] == rep and t["count"] == count]
    require(len(pair) == 2 and {t["mode"] for t in pair} == {"W3", "W4"} and
            pair[0]["seed"] == pair[1]["seed"] and all(t["checkVersions"] for t in pair), "Invalid pair")
    for i, trial in enumerate(plan, 1):
        require((trial_dir(folder, i, trial) / "result.json").is_file(), "Finish the main campaign first")
    dest = folder / f"recheck-{rep}-{count}"
    snapshot = manifest()
    original = read(folder / "manifest.json")["sha256"]
    for name in ("experiments/workload.js", "experiments/pace.js", ".lab/builder/fedchain",
                 ".lab/builder/bin/run", ".deps/caliper/package-lock.json"):
        require(snapshot["sha256"][name] == original[name], f"{name} changed")
    if not dest.exists():
        dest.mkdir()
        save(dest / "plan.json", pair)
        save(dest / "manifest.json", snapshot)
    require(read(dest / "plan.json") == pair, "Recheck plan changed")
    changed = False
    try:
        for i, trial in enumerate(pair, 1):
            out = trial_dir(dest, i, trial)
            if not (out / "result.json").exists():
                if out.exists() and not (out / "origin").exists():
                    archive_incomplete(out)
                changed = True
                run(out, trial)
    finally:
        if changed:
            status(batch(10, "4s") + 1)
    rows = verified(dest)
    first, second = [dest / r["label"] for r in rows]
    require(read(first / "end.json") == read(second / "start.json"), "Non-contiguous pair")
    heights = [boundaries(first, pair[0], None)]
    heights.append(boundaries(second, pair[1], heights[0]))
    write_csv(dest / "heights.csv", heights)
    write_csv(dest / "trials.csv", rows)
    write_csv(dest / "pairs.csv", paired(rows))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("rep", type=int)
    parser.add_argument("count", type=int)
    args = parser.parse_args()
    with exclusive(), keep_awake():
        recheck(args.folder, args.rep, args.count)
