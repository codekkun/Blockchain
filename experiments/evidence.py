"""Export only relative, non-secret observations from the reserve experiment.

Run after study.py report. Raw Caliper logs, connection files and identities stay local.
"""
import argparse
import csv
from collections import defaultdict
from pathlib import Path

from audit import read, records, require
from run import save, write_csv
from versions import check_version


def seconds(out, start, duration):
    """Group by actual issue time. A late commit still belongs to its issue second."""
    names = ("sent", "valid", "mvcc", "missing", "ok500", "ok1000", "ok2000")
    bins = [dict(second=i, **dict.fromkeys(names, 0)) for i in range(duration)]
    clients = {}
    with (out / "joined.csv").open(newline="", encoding="utf8") as src:
        for r in csv.DictReader(src):
            sent = int(r["sent"]) - start
            commit = int(r["commit"]) - start if r["commit"] else None
            clients[r["txid"]] = (sent, commit)
            if not 0 <= sent < duration*1000:
                continue
            item = bins[sent//1000]
            item["sent"] += 1
            result = r["result"]
            require(result in ("valid", "mvcc", "not_in_block"), "Unsupported validation status")
            item["missing" if result == "not_in_block" else result] += 1
            if result == "valid":
                require(commit is not None and commit >= sent, "Invalid commit clock")
                for k in (500, 1000, 2000):
                    item[f"ok{k}"] += commit-sent <= k
    return bins, clients


def case_for(out, clients, duration):
    """Return a short history around the first observed conflict with a known predecessor."""
    latest = {}
    sequences = defaultdict(list)
    selected = None
    for tx in records(out / "blocks.jsonl"):
        if "org" not in tx:
            continue
        key = tx["org"]
        before = latest.setdefault(key, (tx["readBlock"], tx["readIndex"]))
        stale = check_version(tx, latest)
        sent, commit = clients[tx["txid"]]
        history = sequences[key]
        if (selected is None and stale and 0 <= sent < duration * 1000 and
                len(history) >= 2 and history[-1]["code"] == 0):
            selected = (key, len(history))
        history.append(dict(txid=tx["txid"], sentMs=sent, commitMs=commit, code=tx["code"],
                            read=[tx["readBlock"], tx["readIndex"]], before=before,
                            position=[tx["height"], tx["index"]], after=latest[key]))
    if selected:
        key, pos = selected
        return dict(org=key, transactions=sequences[key][pos-2:pos+4])
    return None


def observations(directory, raw):
    """Require all fields to be selected explicitly. Never copy entire log rows."""
    by_second, triggers, samples, observations_ = [], [], [], []
    with (directory / "trials.csv").open(encoding="utf8", newline="") as src:
        rows = list(csv.DictReader(src))
    with (directory / "heights.csv").open(encoding="utf8", newline="") as src:
        heights = {(r["batch"], r["label"]): r for r in csv.DictReader(src)}
    for row in rows:
        identity = {k: row[k] for k in ("scenario", "policy", "rep")}
        out = raw / row["batch"] / row["label"]
        require(out.resolve().is_relative_to(raw.resolve()), "Path outside run directory")
        trial = read(out / "trial.json")
        require(all(str(trial[k]) == v for k, v in identity.items()) and int(row["seed"]) == trial["seed"],
                "Wrong raw trial")
        start = read(out / "origin") + trial["warmup"]*1000
        boundary = heights[row["batch"], row["label"]]
        block = read(out / "start.json")
        require(block["currentBlockHash"] == boundary["startBlockHash"], "Wrong start block")
        boundary["previousBlockHash"] = block["previousBlockHash"]
        duration = int(float(row["seconds"]))
        bins, clients = seconds(out, start, duration)
        for public, detail in (("sent", "sent"), ("valid", "issuedValid"), ("mvcc", "issuedMVCC"),
                               ("missing", "issuedNotInBlock"), ("ok500", "valid500"),
                               ("ok1000", "valid1000"), ("ok2000", "valid2000")):
            require(sum(b[public] for b in bins) == int(row[detail]), f"{out.name}: {public}")
        by_second.extend(dict(identity, **b) for b in bins)
        if (out / "observations.jsonl").exists():
            for r in records(out / "observations.jsonl"):
                observations_.append(dict(identity, tickMs=r["tick"]-start, busy=int(r["busy"]),
                                          rate=r.get("rate"), queued=r.get("queued"),
                                          current=r.get("current"), target=r.get("target"),
                                          change=int(r.get("change", False))))
                if r.get("change"):
                    triggers.append(dict(identity, decisionMs=r["tick"]-start, rate=round(r["rate"], 3),
                                         queued=r["queued"], current=r["current"], target=r["target"]))
        # One concrete, synthetic-key example per scenario and policy at most.
        if not any((r["policy"], r["scenario"]) == (row["policy"], row["scenario"]) for r in samples):
            case = case_for(out, clients, duration)
            if case:
                samples.append(dict(identity, batch=row["batch"], label=row["label"], **case))
    require(len(triggers) == sum(int(r["switches"]) for r in rows), "Incomplete controller decisions")
    write_csv(directory / "seconds.csv", by_second)
    write_csv(directory / "heights.csv", list(heights.values()))
    if triggers:
        write_csv(directory / "decisions.csv", triggers)
    if observations_:
        write_csv(directory / "controller.csv", observations_)
    save(directory / "cases.json", samples)
    print(len(by_second), "issue windows,", len(triggers), "control events,", len(samples), "key histories")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("raw", type=Path)
    args = parser.parse_args()
    observations(args.directory, args.raw)
