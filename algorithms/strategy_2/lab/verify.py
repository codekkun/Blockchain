"""Publish anonymous evidence from a finished local trial, or verify it offline."""
import argparse
from collections import Counter
import csv
import gzip
import hashlib
import io
import json
from pathlib import Path
import shutil

from algorithms.interface import decide, new_trial
from .metrics import replay

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results"
FIELDS = ("trial mode target send_s actual sent_all committed retries seconds total ratio "
          "drain_s all_delay coverage timeout rejected peak pending pending_series "
          "valid mvcc blocks switches cores throttle_fraction").split()


def check(value, why):
    if not value:
        raise ValueError(why)


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def save(path, obj):
    with path.open("x", encoding="utf8", newline="\n") as f:
        json.dump(obj, f, indent=2, ensure_ascii=False)
        f.write("\n")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def export_one(src, dest):
    """Keep no client IDs, arguments, credentials, host paths or absolute timestamps."""
    dest.mkdir(parents=True)
    stats = read(src / "metrics.json")
    check(stats["input_ok"] and not stats["unresolved"], "Unusable trial")
    check(stats == replay(src / "rows.csv.gz", stats["send_s"], stats["target"]), "Replay mismatch")
    origin = int((src / "origin").read_text())
    observed = dict(json.loads(line) for line in (src / "observed.jsonl").read_text().splitlines())
    events = []
    for raw in read(src / "events.json"):
        events.append(dict(size=raw["count"], block=raw["block"], timeout=raw["timeout"],
                           issued=raw["decision"]-origin, effective=observed[raw["block"]]-origin,
                           returned=raw["returned"]-origin))
    shutil.copyfile(src / "rows.csv.gz", dest / "rows.csv.gz")
    save(dest / "trial.json", dict(
        name=src.name, sha256=digest(dest / "rows.csv.gz"), target=stats["target"],
        send_s=stats["send_s"], initial=10, timeout="4s", changes=events,
        height_before=read(src / "start.json")["height"], height_after=read(src / "end.json")["height"],
        observations=read(src / "decisions.json"), quota=read(src / "quota.json"),
        retries=read(src / "retries.json"),
        samples=read(src / "cpu.json")))


def verify_one(folder):
    data = read(folder / "trial.json")
    trial, mode, rate = folder.name.split("-")
    check(data["name"] == folder.name and int(rate) == data["target"], "Trial mismatch")
    check(data["initial"] == 10 and data["timeout"] == "4s", "Not starting at 10 / 4 s")
    rows = folder / "rows.csv.gz"
    check(data["sha256"] == digest(rows), "Changed row file")
    result = replay(rows, data["send_s"], int(rate))
    check(result["input_ok"] and not result["unresolved"], "Incomplete trial")
    changes = data["changes"]
    slots = Counter({int(k): v for k, v in data["retries"].items()})
    with gzip.open(rows, "rt", encoding="ascii", newline="") as raw:
        slots.update(int(r["block"]) for r in csv.DictReader(raw) if r["block"])
    capacities = {e["block"]: e["size"] for e in changes}
    check(len(capacities) == len(changes) and not (slots.keys() & capacities.keys()), "Config overlap")
    heights = range(data["height_before"], data["height_after"])
    check(set(heights) == slots.keys() | capacities.keys(), "Incomplete range")
    size = 10
    for height in heights:
        if height in capacities:
            size = capacities[height]
        else:
            check(0 < slots[height] <= size, "Overfilled block")
    result["retries"] = sum(data["retries"].values())
    check(data["height_after"] - data["height_before"] == len(slots) + len(changes),
          "Height mismatch")
    check(mode != "fixed" or not changes, "Fixed arm changed")
    model = new_trial(mode if mode == "fixed" else "strategy_2." + mode)
    check(model is not None and data["observations"], "Missing policy or observations")
    idx, current, last = 0, 10, 1000
    for obs in data["observations"]:
        when = obs["ms"]
        check(last + 1000 <= when < data["send_s"] * 1000, "Bad decision window")
        check(obs["current"] == current, "Unexpected readback")
        choice = decide(model, obs["sent"], obs["throughput"], obs["latency"], obs["pending"], current)
        check(choice == obs["choice"], "Decision replay mismatch")
        if choice != current:
            ev = changes[idx]
            check(ev["size"] == choice and ev["issued"] == when and ev["timeout"] == "4s",
                  "Configuration mismatch")
            check(when <= ev["effective"] <= ev["returned"], "Configuration clock mismatch")
            idx += 1
            current = choice
        last = when
    check(idx == len(changes), "Unexplained changes")
    quota = data["quota"]
    check(quota["cpu_max"] == "15000 100000" and quota["cpuset"] == "2", "Wrong cap")
    samples = data["samples"]
    check(samples[0]["t"] <= 0 and samples[-1]["t"] >= result["last_commit_ms"], "CPU coverage")
    check(max(y["t"]-x["t"] for x, y in zip(samples, samples[1:])) < 15000, "CPU sampling gap")
    lo, hi = (min(samples, key=lambda s: abs(s["t"]-t)) for t in (0, result["last_commit_ms"]))
    cores = (hi["usage_usec"]-lo["usage_usec"]) / (hi["t"]-lo["t"]) / 1000
    frac = (hi["nr_throttled"]-lo["nr_throttled"]) / (hi["nr_periods"]-lo["nr_periods"])
    check(0 < cores < .16 and 0 <= frac <= 1, "CPU outside expected range")
    return dict(result, trial=trial, mode=mode, switches=idx, cores=cores, throttle_fraction=frac)


def verify(folder, create=False):
    scores = [verify_one(x) for x in sorted(folder.glob("[0-9][0-9]-*"))]
    check(scores, "No trials")
    table = io.StringIO()
    w = csv.DictWriter(table, FIELDS, extrasaction="ignore", lineterminator="\n")
    w.writeheader()
    for score in scores:
        w.writerow({k: round(v, 6) if type(v) is float else v for k, v in score.items()})
    output = folder / "scores.csv"
    if create:
        with output.open("x", encoding="utf8", newline="") as f:
            f.write(table.getvalue())
    check(table.getvalue() == output.read_text(encoding="utf8"), "Stale score table")
    print(folder.name, len(scores), "rounds,", sum(s["sent_all"] for s in scores), "requests verified")
    return scores


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--export", type=Path, help="finished local batch")
    parser.add_argument("--results", type=Path, default=RESULTS)
    opts = parser.parse_args()
    if opts.export:
        dest = opts.results / opts.export.name
        dest.mkdir(parents=True, exist_ok=False)
        for src in sorted(opts.export.glob("[0-9][0-9]-*")):
            export_one(src, dest / src.name)
        verify(dest, create=True)
    else:
        batches = sorted(opts.results.glob("*/scores.csv"))
        check(batches, "No results")
        for table in batches:
            verify(table.parent)


if __name__ == "__main__":
    main()
