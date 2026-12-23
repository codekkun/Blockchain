"""Publish anonymous evidence from a finished local trial, or verify it offline."""
import argparse
from bisect import bisect_left
from collections import Counter
import csv
import gzip
import hashlib
import io
import json
from pathlib import Path
import shutil
from statistics import mean

from algorithms.interface import decide, new_trial
from .metrics import replay

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results"
FIELDS = ("trial mode target send_s actual sent_all committed retries seconds total ratio "
          "drain_s all_delay coverage timeout rejected peak pending pending_series "
          "valid mvcc blocks switches cores throttle_fraction cpu_tail_ms "
          "slot_blocks last_slot_ms through_last_slot_tps").split()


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
    retries = read(src / "retries.json")
    events = []
    for raw in read(src / "events.json"):
        events.append(dict(size=raw["count"], block=raw["block"], timeout=raw["timeout"],
                           issued=raw["decision"]-origin, effective=observed[raw["block"]]-origin,
                           returned=raw["returned"]-origin))
    shutil.copyfile(src / "rows.csv.gz", dest / "rows.csv.gz")
    save(dest / "trial.json", dict(
        name=dest.name, sha256=digest(dest / "rows.csv.gz"), target=stats["target"],
        send_s=stats["send_s"], initial=10, timeout="4s", changes=events,
        height_before=read(src / "start.json")["height"], height_after=read(src / "end.json")["height"],
        observations=read(src / "decisions.json"), quota=read(src / "quota.json"),
        retries=retries, retry_ms={k: observed[int(k)] - origin for k in retries},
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
    retry_times = {int(k): t for k, t in data["retry_ms"].items()}
    check(slots.keys() == retry_times.keys() and all(n > 0 for n in slots.values()),
          "Inconsistent retry evidence")
    times = dict(retry_times)
    commits = []
    with gzip.open(rows, "rt", encoding="ascii", newline="") as raw:
        for row in csv.DictReader(raw):
            if row["block"]:
                h, t = int(row["block"]), int(row["commit_ms"])
                slots[h] += 1
                check(times.setdefault(h, t) == t, "Inconsistent commit time")
                commits.append(t)
    commits.sort()
    capacities = {e["block"]: e["size"] for e in changes}
    check(len(capacities) == len(changes) and not (slots.keys() & capacities.keys()), "Config overlap")
    heights = range(data["height_before"], data["height_after"])
    check(set(heights) == slots.keys() | capacities.keys(), "Incomplete range")
    result["slot_blocks"] = len(slots)
    result["last_slot_ms"] = times[max(slots)]
    result["through_last_slot_tps"] = result["committed"] * 1000 / result["last_slot_ms"]
    times.update({e["block"]: e["effective"] for e in changes})
    check(all(times[h] <= times[h+1] for h in heights[:-1]), "Non-monotonic timestamps")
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
        # Live Peer logs count physical slots. Reject any window where that
        # differs from the de-duplicated transaction IDs audited after the run.
        count = bisect_left(commits, when) - bisect_left(commits, when - 2000)
        check(obs["throughput"] == count / 2, "Window differs from unique commits")
        check(obs["current"] == current, "Unexpected readback")
        if idx:
            check(when >= changes[idx - 1]["returned"], "Decision before readback")
        choice = decide(model, obs["sent"], obs["throughput"], obs["latency"], obs["pending"], current)
        check(choice == obs["choice"], "Decision replay mismatch")
        if choice != current:
            check(idx < len(changes), "Missing configuration change")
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
    check(samples[0]["t"] <= 0 and samples[-1]["t"] >= result["send_s"]*1000, "CPU coverage")
    cpu_tail = max(0, result["last_commit_ms"] - samples[-1]["t"])
    check(max(y["t"]-x["t"] for x, y in zip(samples, samples[1:])) < 15000, "CPU sampling gap")
    lo, hi = (min(samples, key=lambda s: abs(s["t"]-t)) for t in (0, result["last_commit_ms"]))
    cores = (hi["usage_usec"]-lo["usage_usec"]) / (hi["t"]-lo["t"]) / 1000
    frac = (hi["nr_throttled"]-lo["nr_throttled"]) / (hi["nr_periods"]-lo["nr_periods"])
    check(0 < cores < .16 and 0 <= frac <= 1, "CPU outside expected range")
    return dict(result, batch=folder.parent.name, trial=trial, mode=mode, switches=idx, cpu_tail_ms=cpu_tail,
                cores=cores, throttle_fraction=frac)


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


def group_trials(scores):
    """Retain every 60 s repetition, in batch and trial order. Exclude warm-ups."""
    cells = {}
    for row in scores:
        if row["send_s"] == 60:
            key = row["mode"], row["target"]
            cells.setdefault(key, []).append(row)
    return cells


def classify(row, lower):
    # A lower point may be missing, or may itself have divergent repeats.
    # Use latency as evidence only if confirmed across all usable comparisons.
    higher_delay = (lower and row["coverage"] >= .95 and
                    all(low["coverage"] >= .95 and row["all_delay"] >= low["all_delay"] * 1.2
                        for low in lower))
    if row["ratio"] >= .95 and not row["backlog"]:
        return "tracking"
    if row["ratio"] < .95 and (row["backlog"] or higher_delay):
        return "candidate"
    return "inconclusive"


def decision_check(folder):
    """Compare policies on a common history, stopping at the first divergence."""
    v1, v2 = (new_trial("strategy_2." + m) for m in ("v001", "v002"))
    check(v1 is not None and v2 is not None, "Missing strategy")
    observations = read(folder / "trial.json")["observations"]
    for obs in observations:
        args = (obs["sent"], obs["throughput"], obs["latency"], obs["pending"], obs["current"])
        a, b = decide(v1, *args), decide(v2, *args)
        if a != b:
            return f'first difference at {obs["ms"]} ms: v001={a}, v002={b}'
        check(a == obs["choice"], "Inconsistent common history")
    return f"same over {len(observations)} decisions"


def compare(scores):
    cells = group_trials(scores)
    print("batch        strategy target    TPS    ratio    mean_s  coverage   drain_s  screen")
    for (mode, target), trials in sorted(cells.items()):
        for row in trials:
            screen = classify(row, cells.get((mode, target - 100)))
            delay = "NA" if row["all_delay"] is None else f'{row["all_delay"]:.3f}'
            print(f'{row["batch"]}/{row["trial"]} {mode:9} {target:4} {row["total"]:8.2f} '
                  f'{row["ratio"]:8.2%} {delay:>9} {row["coverage"]:8.2%} {row["drain_s"]:9.3f}  {screen}')
    for mode in sorted({k[0] for k in cells}):
        if all((mode, t) in cells for t in (200, 300)):
            groups = [cells[mode, t] for t in (200, 300)]
            first = mean(group[0]["ratio"] for group in groups)
            avg = mean(mean(row["ratio"] for row in group) for group in groups)
            print(f"{mode}  mean high-load attainment: first {first:.2%}, with repeats {avg:.2%}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--export", type=Path, help="finished local batch")
    parser.add_argument("--results", type=Path, default=RESULTS)
    opts = parser.parse_args()
    if opts.export:
        dest = opts.results / opts.export.name
        dest.mkdir(parents=True, exist_ok=False)
        for src in sorted(opts.export.glob("[0-9][0-9]-*")):
            tail = src.with_name("tail-" + src.name)
            export_one(tail if tail.is_dir() else src, dest / src.name)
        verify(dest, create=True)
    else:
        batches = sorted(opts.results.glob("*/scores.csv"))
        check(batches, "No results")
        scores = [score for table in batches for score in verify(table.parent)]
        compare(scores)
        for row in scores:
            if row["mode"] in ("v001", "v002") and row["send_s"] == 60:
                path = opts.results / row["batch"] / f'{row["trial"]}-{row["mode"]}-{row["target"]}'
                print(path.parent.name, path.name, decision_check(path))


if __name__ == "__main__":
    main()
