"""Recheck completed trials and summarize P0, W4, saturation or screening results offline."""
import argparse
from collections import defaultdict
import csv
from pathlib import Path
import statistics

import saturation
from audit import audit, read, require
from run import trial_dir, write_csv
from versions import verify_versions


def verified(folder, partial=False):
    plan = read(folder / "plan.json")
    rows = []
    for i, t in enumerate(plan, 1):
        out = trial_dir(folder, i, t)
        if partial and not (out / "result.json").exists():
            continue
        require((out / "result.json").is_file(), f"Trial not completed: {out.name}")
        require(t == read(out / "trial.json"), f"Trial changed: {out.name}")
        data = audit(out)
        old = read(out / "result.json")
        require(all(data[k] == v for k, v in old.items()), f"Result changed: {out.name}")
        rows.append(dict(rep=t.get("rep", 0), rate=t["stages"][0][1], **data))
    require(rows, "No completed trials found")
    return rows


def group_stats(rows):
    groups = defaultdict(list)
    for r in rows:
        groups[(r["rate"], r["count"], r["timeout"], r["mode"])].append(r)
    stats = []
    for (rate, count, timeout, mode), group in sorted(groups.items()):
        tps = [r["validTPS"] for r in group]
        result = dict(rate=rate, count=count, timeout=timeout, mode=mode, reps=len(tps),
                      validTPSMedian=statistics.median(tps),
                      validTPSSd=statistics.stdev(tps) if len(tps) > 1 else None,
                      validTPSMin=min(tps), validTPSMax=max(tps))
        for key in ("sentTPS", "blockTPS", "validTPS", "validPct", "mvccPct", "failPct",
                    "timeoutPct", "p95Ms", "peakLagBlocks", "peakSameKey", "waitMs", "drainMs"):
            values = [r[key] for r in group]
            result[key+"Mean"] = statistics.mean(values) if None not in values else None
        for key in ("n", "valid", "mvcc", "mvccSameBlock", "mvccCrossBlock", "other", "notInBlock",
                    "unknown", "endorsementMismatch", "timeouts", "timeoutsValid", "keyOverlaps"):
            result[key+"Total"] = sum(r[key] for r in group)
        stats.append(result)
    return stats


def paired(rows):
    """All deltas use the same seed, repetition and rate. Do not pair across missing trials."""
    batches = defaultdict(dict)
    for r in rows:
        batch = batches[r["rep"], r["rate"], r["seed"]]
        arm = (r["mode"], r["count"], r["timeout"])
        require(arm not in batch, f"Duplicate condition {arm}")
        batch[arm] = r
    result = []
    for (rep, rate, seed), batch in sorted(batches.items()):
        for (mode, count, timeout), target in sorted(batch.items()):
            baseline = []
            if mode in ("W2", "W3", "W4") and timeout == "4s":
                baseline.append(({"W2": "W1", "W3": "W2", "W4": "W3"}[mode], count, timeout))
            if count != 10 and timeout == "4s":
                baseline.append((mode, 10, timeout))
            if timeout != "4s":
                baseline.append((mode, count, "4s"))
            for arm in baseline:
                if arm not in batch:
                    continue
                base = batch[arm]
                row = dict(rep=rep, rate=rate, seed=seed, target=target["label"], base=base["label"])
                keys = ("validTPS", "valid", "p95Ms", "mvccPct", "failPct")
                if "versionedReads" in target:
                    keys += ("blockTPS", "timeouts", "peakLagBlocks", "drainMs")
                for key in keys:
                    row[key+"Delta"] = target[key]-base[key] if None not in (target[key], base[key]) else None
                if "versionedReads" in target:
                    # validTPS = blockTPS - invalidTPS, all in the same commit window.
                    row["avoidedInvalidTPS"] = row["validTPSDelta"] - row["blockTPSDelta"]
                result.append(row)
    return result


def replay(clients, keys):
    """Reassign a disjoint ring to each worker while keeping measured times fixed."""
    require(keys > 0 and keys % 10 == 0, "Pool size must be divisible by 10")
    pending, unsettled = {}, {}
    overlaps = before_completion = 0
    for r in clients:
        key = (r["worker"], int(r["seq"]) % (keys//10))
        sent, final = int(r["sent"]), int(r["final"])
        overlaps += pending.get(key, 0) > sent
        before_completion += unsettled.get(key, 0) > sent
        pending[key] = max(pending.get(key, 0), final)
        unsettled[key] = max(unsettled.get(key, 0), final, int(r["commit"] or 0))
    return overlaps, before_completion


def pool_replay(folder, rows):
    table = []
    for r in rows:
        if r["mode"] != "W3":
            continue
        with (folder / r["label"] / "joined.csv").open(newline="", encoding="utf8") as f:
            clients = list(csv.DictReader(f))
        for keys in (100, 1000, 10000, 20000):
            overlaps, unsettled = replay(clients, keys)
            if keys == 100:
                require(overlaps == r["keyOverlaps"], "Replay differs from original W3 key assignment")
            table.append(dict(label=r["label"], rate=r["rate"], count=r["count"], timeout=r["timeout"],
                              rep=r["rep"], n=r["n"], keys=keys, beforeReceipt=overlaps,
                              beforeReceiptOrCommit=unsettled, overlapPct=100*unsettled/r["n"]))
    return table


def report(folder, partial):
    rows = verified(folder, partial)
    prefix = "partial-" if partial else ""
    if "policy" in rows[0]:
        from dynamic_stats import tables_for
        tables = tables_for(folder, rows, partial)
    elif read(folder / "plan.json")[0].get("study") == "drain-01":
        from drain import tables_for
        tables = tables_for(folder, rows, partial)
    else:
        tables = {"trials": rows, "groups": group_stats(rows), "pairs": paired(rows),
                  "pool-replay": pool_replay(folder, rows)}
    if read(folder / "plan.json")[0].get("saturation"):
        tables.update(saturation.analyze(folder, rows))
    elif not partial and any(r["mode"] == "W4" for r in rows) and not (
            len(rows) == 2 and folder.name.startswith("recheck-") and not (folder / "preload-W3").exists()):
        tables.update(verify_versions(folder, rows))
    for name, table in tables.items():
        if table:
            for row in table:
                for key, value in row.items():
                    if isinstance(value, float):
                        row[key] = round(value, 5)
            write_csv(folder / f"{prefix}{name}.csv", table)
    print(f"{len(rows)} trials, {sum(r['n'] for r in rows)} requests, "
          f"{sum(r['unknown'] for r in rows)} unknown, {len(tables['pairs'])} paired comparisons")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--partial", action="store_true")
    args = parser.parse_args()
    report(args.folder, args.partial)
