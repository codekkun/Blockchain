"""Publish and replay compact W3 transaction records without identities or host timestamps.

Use --export RAW_ROOT only after the original full audit and evidence.py. The default
rechecks the published CSVs offline. No Fabric, Caliper or third-party packages required.
"""
import argparse
from collections import Counter, defaultdict
import csv
import gzip
import io
import json
from pathlib import Path
import re

from analyze_dynamic import score, windows
from audit import read, records, require
from compare_study import PUBLISHED, key, table
from versions import check_version

COLUMNS = ("trial", "worker", "seq", "sentMs", "finalMs", "success", "timeout", "endorsementMismatch",
           "height", "index", "readBlock", "readIndex", "commitMs", "code")
RESULT = {0: "valid", 11: "mvcc", None: "not_in_block"}


def extract(folder, order):
    start = read(folder / "origin") + read(folder / "trial.json")["warmup"]*1000
    ledger = {r["txid"]: r for r in records(folder / "blocks.jsonl") if "org" in r}
    with (folder / "joined.csv").open(encoding="utf8", newline="") as f:
        for t in csv.DictReader(f):
            tx = ledger.pop(t["txid"], None)
            require(t["status"] in ("success", "failed") and
                    all(t[k] in ("True", "False") for k in ("timeout", "endorsementMismatch")),
                    "Unexpected client fields")
            version = [None]*6
            if tx:
                require((t["org"], int(t["height"]), int(t["index"]), int(t["code"])) ==
                        (tx["org"], tx["height"], tx["index"], tx["code"]), "Join disagrees with ledger")
                version = [tx["height"], tx["index"], tx["readBlock"], tx["readIndex"],
                           int(t["commit"])-start, tx["code"]]
            require(t["result"] == RESULT[version[-1]], "Outcome disagrees with ledger")
            yield (order, int(t["worker"]), int(t["seq"]), int(t["sent"])-start, int(t["final"])-start,
                   int(t["status"] == "success"), int(t["timeout"] == "True"),
                   int(t["endorsementMismatch"] == "True"), *version)
    require(not ledger, "Transactions without client records")


def export(path, raw, trials):
    path.parent.mkdir(exist_ok=True, parents=True)
    tmp = path.with_suffix(".tmp")
    with tmp.open("wb") as fp, gzip.GzipFile(filename="", mode="wb", fileobj=fp, mtime=0, compresslevel=6) as gz, \
            io.TextIOWrapper(gz, encoding="ascii", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(COLUMNS)
        for i, t in enumerate(trials, 1):
            folder = raw / t["batch"] / t["label"]
            require(folder.resolve().is_relative_to(raw.resolve()), "Trial outside raw folder")
            writer.writerows(extract(folder, i))
    tmp.replace(path)


def rows_from(path, n, quotas=None):
    if quotas is None:
        quotas = [14500]*n
    require(len(quotas) == n and all(q > 0 and q % 10 == 0 for q in quotas), "Wrong replay quotas")
    with gzip.open(path, "rt", encoding="ascii", newline="") as f:
        rows = csv.reader(f)
        require(tuple(next(rows)) == COLUMNS, "Wrong replay format")
        for i in range(1, n+1):
            batch = []
            for _ in range(quotas[i-1]):
                record = next(rows, [])
                require(len(record) == len(COLUMNS) and record[0] == str(i), "Missing transaction or wrong trial")
                batch.append(tuple(int(v) if v else None for v in record[1:]))
            yield batch
        require(next(rows, None) is None, "Extra records")


def match_scores(clients, spans, row):
    values = score(clients, spans)
    for k, value in values.items():
        require(row[k] == "" if value is None else round(value, 5) == float(row[k]), f"{k} differs in {key(row)}")


def check_blocks(trial, heights, changes, sizes, observed):
    """Check config positions, data block capacity and monotonic Org1 observations."""
    config = {int(e["block"]):e for e in changes}
    require(len(config) == len(changes) == int(trial["switches"]) and
            list(config) == sorted(config), "Out-of-order configuration")
    begin, end = int(heights["startHeight"]), int(heights["endHeight"])
    require(len(sizes) == int(trial["blocks"]) and len(sizes)+len(config) == end-begin and
            not sizes.keys() & config.keys() and sizes.keys() | config.keys() == set(range(begin, end)),
            "Ledger range differs")
    capacity = int(trial["count"])
    previous = None
    for h in range(begin, end):
        if h in config:
            capacity = int(config[h]["count"])
            stamp = int(config[h]["effectiveMs"])
        else:
            require(0 < sizes[h] <= capacity, f"Block {h} exceeds the configured capacity")
            stamp = observed[h]
        require(previous is None or stamp >= previous, "Non-monotone block observations")
        previous = stamp


def replay(trial, records_, latest, heights, changes, samples, quota=14500, duration=90):
    """Rebuild send windows and replay writes in block order, carrying key state between trials."""
    clients, seen, indexed = [], set(), {}
    counts, observed = Counter(), {}
    bins = [Counter() for _ in range(duration)]
    for worker, seq, sent, final, ok, timeout, mismatch, h, idx, rb, ri, commit, code in records_:
        require(0 <= worker < 10 and 1 <= seq <= quota//10 and (worker, seq) not in seen, "Worker quota")
        seen.add((worker, seq))
        require(ok in (0, 1) and timeout in (0, 1) and mismatch in (0, 1) and sent <= final, "Client record")
        require(code in RESULT and (not ok or code == 0), "Unconfirmed success or unexpected validation code")
        result = RESULT[code]
        counts[result] += 1
        counts["timeouts"] += timeout
        counts["endorsementMismatch"] += mismatch
        clients.append((sent, final, commit, result, bool(ok)))
        if code is None:
            require(h is idx is rb is ri is commit is None and not ok, "Unexpected block data")
        else:
            require((h, idx) not in indexed and min(h, idx, rb, ri) >= 0 and commit >= sent, "Block record")
            require(observed.setdefault(h, commit) == commit, "Inconsistent commit time within a block")
            indexed[h, idx] = (f"org{10*worker+seq%10}", rb, ri, code, sent, commit)
        if 0 <= sent < duration*1000:
            b = bins[sent//1000]
            b["sent"] += 1
            b["missing" if code is None else result] += 1
            if code == 0:
                for ms in (500, 1000, 2000):
                    b[f"ok{ms}"] += commit-sent <= ms
    require(len(seen) == quota, "Missing requests")
    for k in ("valid", "mvcc", "timeouts", "endorsementMismatch", "notInBlock"):
        require(int(trial[k]) == counts["not_in_block" if k == "notInBlock" else k], f"{k} differs")
    require(int(trial["clientFailed"]) == sum(not row[-1] for row in clients), "Client failures differ")
    sizes = Counter()
    for (h, idx), (org, rb, ri, code, sent, commit) in sorted(indexed.items()):
        require(sizes[h] == idx, "Block index gap")
        sizes[h] += 1
        # Bootstrap each key from its first read, then retain it throughout the batch.
        latest.setdefault(org, (rb, ri))
        before = latest[org]
        check_version(dict(height=h, index=idx, org=org, readBlock=rb, readIndex=ri, code=code), latest)
        if (h, idx) in samples:
            key_name, item = samples.pop((h, idx))
            require(key_name == org and item["read"] == [rb, ri] and item["before"] == list(before)
                    and item["after"] == list(latest[org]) and item["code"] == code and
                    (item["sentMs"], item["commitMs"]) == (sent, commit), "Example differs")
    check_blocks(trial, heights, changes, sizes, observed)
    require(not samples, "Example not found")
    return clients, bins


def index_heights(trials, heights, batches):
    """Match every trial to exactly one boundary record in the declared batches."""
    labels = {(r["batch"], r["label"]): r for r in heights}
    expected = {(r["batch"], r["label"]) for r in trials}
    require(trials and {r["batch"] for r in trials} == set(batches), "Missing or extra batch")
    require(len(expected) == len(trials) == len(labels) == len(heights) and set(labels) == expected,
            "Missing or duplicate ledger boundary")
    for r in trials:
        h = labels[r["batch"], r["label"]]
        require(h["count"] == r["count"] and h["timeout"] == r["timeout"], "Wrong block parameters")
    return labels


def verify(directory, raw=None, batch=None):
    env = read(directory / "environment.json")
    trials, detail, changes, seconds, examples = (defaultdict(list) for _ in range(5))
    rows = table(directory, "trials")
    heights = index_heights(rows, table(directory, "heights"), env["batches"])
    for t in rows:
        trials[t["batch"]].append(t)
    for name in ("phases", "segments", "high_intervals"):
        for r in table(directory, name):
            detail[key(r)].append(r)
    for group, name in ((changes, "changes"), (seconds, "seconds")):
        for r in table(directory, name):
            group[key(r)].append(r)
    for case in json.loads((directory / "cases.json").read_text(encoding="utf8")):
        examples[key(case)].append(case)
    require(batch is None or batch in trials, "Unknown batch")
    total = 0
    for name, group in trials.items():
        if batch is not None and name != batch:
            continue
        require(re.fullmatch(r"[A-Za-z0-9_-]+", name) and len(group) == 6, "Invalid batch")
        path = directory / "records" / (name + ".csv.gz")
        if raw is not None:
            export(path, raw, group)
        latest = {}
        for i, rows in enumerate(rows_from(path, len(group))):
            trial = group[i]
            k = key(trial)
            plan = env["batches"][name]["plan"][i]
            require(key(plan) == k, "Wrong trial")
            samples = {tuple(tx["position"]): (ex["org"], tx) for ex in examples[k] for tx in ex["transactions"]}
            clients, bins = replay(trial, rows, latest, heights[name, trial["label"]], changes[k], samples)
            spans = windows(plan, -1000 * plan["warmup"])
            match_scores(clients, spans, trial)
            for item in detail[k]:
                if "startSec" in item:
                    left = int(float(item["startSec"])*1000)
                    right = left + int(float(item["seconds"])*1000)
                    part = [(left, right, None)]
                else:
                    part = [s for s in spans if s[2] == int(item["rate"])]
                match_scores(clients, part, item)
            require(len(seconds[k]) == len(bins), "Missing second")
            for j, row in enumerate(seconds[k]):
                require(int(row["second"]) == j and all(int(row[v]) == bins[j][v] for v in
                        ("sent", "valid", "mvcc", "missing", "ok500", "ok1000", "ok2000")), "Second differs")
            total += len(clients)
        print(name, "verified", len(group), "trials", flush=True)
    print("Replayed", total, "requests")
    return total


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, nargs="?", default=PUBLISHED)
    parser.add_argument("--export", type=Path, metavar="RAW_ROOT", help="create compact records from audited runs")
    parser.add_argument("--batch", help="select one batch, e.g. reserve-01-waves-r1")
    args = parser.parse_args()
    verify(args.directory, args.export, args.batch)
