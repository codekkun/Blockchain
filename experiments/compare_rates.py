"""Rebuild a W4 rate sweep from audited runs and an optional historical W4 reference."""
import argparse
import hashlib
import json
from pathlib import Path

from audit import read, require
from report import paired, verified
from run import HERE, trial_dir, write_csv
from saturation import analyze, summarize, trace


def reference_rows(folder):
    """Reuse only completed W4 arms, leaving prior archived logs and summaries untouched."""
    for i, t in enumerate(read(folder / "plan.json"), 1):
        if t["mode"] != "W4":
            continue
        out = trial_dir(folder, i, t)
        require(read(out / "trial.json") == t, "Reference schedule mismatch")
        row = read(out / "result.json")
        require(row["unknown"] == 0 and row["n"] == row["versionedReads"] == row["uniqueKeys"],
                "Unverified reference arm")
        yield dict(rep=t["rep"], rate=t["stages"][0][1], **row)


def combine(batches, reference, dest):
    """Aggregate trials as repeats; never treat 15 s segments as independent observations."""
    groups, trials, windows, pairs, heights = [], [], [], [], []
    manifests = {}
    shared = None
    seen = set()
    for path in batches + ([reference] if reference else []):
        source = path.name
        require(source not in manifests, "Duplicate source folder")
        info = read(path / "manifest.json")
        digests = {k: info["sha256"][k] for k in ("experiments/workload.js", "experiments/pace.js",
                   ".lab/builder/fedchain", ".lab/builder/bin/run", ".deps/caliper/package-lock.json")}
        if shared is None:
            shared = digests
        require(shared == digests, f"Workload, pacing, binaries or lockfile changed in {source}")
        meta = {k: info[k] for k in ("created", "git", "docker", "host", "python", "node", "fabric", "sha256")}
        meta["reference"] = path == reference
        meta["images"] = {r["Repository"]+":"+r["Tag"]: r["ID"] for r in json.loads(info["images"])}
        manifests[source] = meta
        if path == reference:
            rows = list(reference_rows(path))
            stats = [trace(path / r["label"], r) for r in rows]
            profiles = [s[0] for s in stats]
            stages = [w for s in stats for w in s[1]]
        else:
            meta["plan"] = read(path / "plan.json")
            rows = verified(path)
            data = analyze(path, rows)
            profiles, stages = data["backlog"], data["segments"]
            heights.extend(dict(batch=source, **h) for h in data["heights"])
            pairs.extend(dict(batch=source, **p) for p in paired(rows))
            initial = path / "initial-versions.json"
            if initial.exists():
                meta["initialVersionsSha256"] = hashlib.sha256(initial.read_bytes()).hexdigest()
        for r in rows:
            key = r["seed"], r["count"], r["rate"]
            require(key not in seen, "Duplicate repeat across sources")
            seen.add(key)
        trials.extend(dict(batch=source, **r) for r in rows)
        groups.extend(dict(batch=source, **p) for p in profiles)
        windows.extend(dict(batch=source, **s) for s in stages)
    dest.mkdir(exist_ok=True, parents=True)
    for name, table in dict(trials=trials, backlog=groups, segments=windows, capacity=summarize(groups),
                            heights=heights, pairs=pairs).items():
        if table:
            write_csv(dest / (name+".csv"), [{k: round(v, 5) if isinstance(v, float) else v
                                               for k, v in r.items()} for r in table])
    files = ("run.py", "report.py", "saturation.py", "compare_rates.py", "plot_rates.py", "audit.py", "versions.py")
    meta = dict(batches=manifests, analysisSha256={f: hashlib.sha256((HERE/f).read_bytes()).hexdigest()
                                                 for f in files})
    (dest / "environment.json").write_text(json.dumps(meta, indent=2)+"\n", encoding="utf8")
    new = [r for r in trials if not manifests[r["batch"]]["reference"]]
    print(len(new), "new trials,", sum(r["n"] for r in new), "requests,", sum(r["valid"] for r in new),
          "valid,", sum(r["unknown"] for r in new), "unknown,", len(trials)-len(new), "reference trials")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dest", type=Path)
    parser.add_argument("batches", type=Path, nargs="+")
    parser.add_argument("--reference", type=Path)
    options = parser.parse_args()
    combine(options.batches, options.reference, options.dest)
