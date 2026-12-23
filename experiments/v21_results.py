"""Offline evidence for Local-Rate V2.1, keeping seed rechecks out of formal pairs."""

import argparse
import gzip
import json
from collections import Counter, defaultdict
from pathlib import Path

import local_v2 as previous
import local_v21 as protocol
import v2_results as common
from audit import percentile, read, require
from local_v21 import DEST, LONG, MS, SHORT, Recovery


def triple(cuts, i):
    """Three consecutive 10-request cuts after an interarrival gap of at least 2W."""
    if i == 0 or i + 2 >= len(cuts):
        return False
    first = cuts[i]["arrivals"][0]
    return first - cuts[i - 1]["arrivals"][-1] >= 400 * MS and all(
        b["reason"] == "local10" and len(b["arrivals"]) == 10 for b in cuts[i : i + 3]
    )


def historical():
    """Replay the first 30 arrivals at each old trigger. No unobserved Raft pauses are inserted."""
    source = read(previous.DEST / "environment.json")["plan"]
    rows = []
    with gzip.open(previous.DEST / "telemetry.jsonl.gz", "rt", encoding="ascii") as f:
        for line in f:
            data = json.loads(line)
            number = data["trial"]
            if number not in (109, 114, 115):
                continue
            t = source[number - 1]
            cuts = data["cuts"]
            for i, b in enumerate(cuts):
                if not triple(cuts, i):
                    continue
                prev = cuts[i - 1]
                # Both windows have expired. Replay only up to the first divergence
                # from the historical cuts, using pre-divergence measured pressures.
                model = Recovery("rate50")
                model.high = prev["high"]
                model.last = prev["arrivals"][-1]
                model.emit(prev["at"])
                suppressed = None
                for k, block in enumerate(cuts[i : i + 3], 1):
                    for j, (a, p) in enumerate(zip(block["arrivals"], block["inflight"]), 1):
                        target, _ = model.step(a, p, 0, j, block["arrivals"][0])
                    if target > 10:
                        suppressed = k
                        break
                    model.emit(block["at"])
                rows.append(
                    {
                        "trial": number,
                        "policy": t["policy"],
                        "scenario": t["scenario"],
                        "height": b["height"],
                        "firstMs": b["arrivals"][0] / MS - t["warmup"] * 1000,
                        "gapMs": (b["arrivals"][0] - prev["arrivals"][-1]) / MS,
                        "priorHigh": prev["high"],
                        "threeBlocksMs": (cuts[i + 2]["at"] - b["arrivals"][0]) / MS,
                        "firstSkippedCut": suppressed,
                    }
                )
    return rows


def wave_stats(data):
    """A planned synchronous wave has the same sequence number on all ten clients."""
    waves = defaultdict(list)
    for r in data:
        waves[r[1]].append(r[7])
    require(all(len(h) == 10 for h in waves.values()), "Partial planned wave")
    complete = [h for h in waves.values() if None not in h]
    split = sum(len(set(h)) > 1 for h in complete)
    valid = [r[-2] - r[2] for r in data if r[-1] == 0]
    return {
        "waves": len(waves),
        "complete": len(complete),
        "split": split,
        "splitPct": 100 * split / len(complete) if complete else None,
        "valid": len(valid),
        "commitP50": percentile(valid, 50),
        "commitP95": percentile(valid, 95),
        "receiptP95": common.outcomes(data)["p95"],
    }


def analyze_trial(base, trial, data, sizes, telemetry, tables):
    if trial["scenario"] == "fall":
        for sample, lag in zip(telemetry["cpu"], telemetry["lag"]):
            tables["lag"].append(dict(**base, sinceDropMs=sample[0] - 15000, lag=lag))
    if trial["scenario"] in ("sync", "burst"):
        for left, _, first, last, rate in common.spans(trial):
            if rate == 250:
                cohort = [r for r in data if first <= r[1] <= last]
                tables["waves"].append(dict(**base, startMs=left, **wave_stats(cohort)))
    cuts = telemetry["cuts"]
    if trial["cutter"] == "official":
        require(not cuts, "Unexpected decisions on official build")
        return []
    events = []
    trace = protocol.validate_cuts(cuts, sizes, trial, events)
    offset = trial["warmup"] * 1000
    for ts, why, gap, pause, flying in events:
        tables["guards"].append(
            dict(
                **base,
                atMs=ts / MS - offset,
                reason=why,
                gapMs=gap / MS,
                pauseMs=pause / MS,
                inflight=flying,
            )
        )
    if trial["cutter"] == "rate30":
        for c in cuts:
            hit = [j for j, (p, n) in enumerate(zip(c["inflight"], c["targets"])) if p >= 2 and n == 50]
            if hit:
                require(all(n == 50 for n in c["targets"][hit[0] :]), "Lock released early")
                tables["locks"].append(
                    dict(
                        **base,
                        height=c["height"],
                        firstHit=hit[0] + 1,
                        reason=c["reason"],
                        size=len(c["arrivals"]),
                        waitMs=(c["at"] - c["arrivals"][0]) / MS,
                    )
                )
    # Keep each recorded pause separate from the time between observed inputs.
    previous_at = None
    records = []
    for i, c in enumerate(cuts):
        for j, (ts, paused) in enumerate(zip(c["arrivals"], c["stalls"])):
            gap = ts - previous_at if previous_at is not None else 0
            previous_at = ts
            records.append((ts / MS - offset, gap, paused, j == 0 and triple(cuts, i)))
    for rate in sorted({span[-1] for span in common.spans(trial)}):
        windows = [(a, b) for a, b, _, _, r in common.spans(trial) if r == rate]

        def inside(x, periods=windows):
            return any(a <= x < b for a, b in periods)

        samples = [x for x in records if inside(x[0])]
        interior = [
            x
            for x in samples
            if x[1] >= 400 * MS and any(a <= x[0] - x[1] / MS and x[0] < b for a, b in windows)
        ]
        if rate == 250:
            for ms, gap, paused, repeated in (x for x in samples if x[1] >= 400 * MS):
                tables["gaps"].append(
                    dict(
                        **base,
                        atMs=ms,
                        gapMs=gap / MS,
                        pauseMs=paused / MS,
                        interior=any(a <= ms - gap / MS and ms < b for a, b in windows),
                        triple=repeated,
                    )
                )
        hits = Counter(why for ts, why, *_ in events if inside(ts / MS - offset))
        reasons = Counter(c["reason"] for c in cuts if inside(c["at"] / MS - offset))
        local = [c for c in cuts if inside(c["at"] / MS - offset)]
        tables["recovery"].append(
            dict(
                **base,
                rate=rate,
                entries=len(samples),
                cuts=len(local),
                idle=reasons["idle"],
                single=sum(len(c["arrivals"]) == 1 for c in local),
                meanSize=sum(len(c["arrivals"]) for c in local) / len(local) if local else None,
                maxGapMs=max((x[1] for x in samples), default=0) / MS,
                gaps400=sum(x[1] >= 400 * MS for x in samples),
                interior400=len(interior),
                interiorTriples=sum(x[3] for x in interior),
                pauses=sum(x[2] > 0 for x in samples),
                pauseMs=sum(x[2] for x in samples) / MS,
                maxPauseMs=max((x[2] for x in samples), default=0) / MS,
                pauses200=sum(x[2] >= 200 * MS for x in samples),
                pauses400=sum(x[2] >= 400 * MS for x in samples),
                triples=sum(x[3] for x in samples),
                restart=hits["restart"],
                wave=hits["wave"],
                local10=reasons["local10"],
                full=reasons["max"],
                pressure=reasons["pressure"],
                timeout=reasons["timeout"],
                fill=reasons["fill"],
            )
        )
    return trace


def summarize_tables(tables):
    refs = {LONG: ["Fixed-30", "Fixed-50-200ms"], SHORT: ["Fixed-30", "Fixed-50-200ms", LONG]}
    common.aggregate(tables, refs)
    tables["historical"] = historical()
    add_lag_summary(tables)
    for r in tables["groups"]:
        subset = [
            s
            for s in tables["scores"]
            if s["phase"] == "paired" and all(s[k] == r[k] for k in ("scenario", "rate", "policy"))
        ]
        r["pass999"] = sum(s["okPct"] >= 99.9 for s in subset)
        peaks = [
            s
            for s in tables["peaks"]
            if s["phase"] == "paired"
            and r["rate"] == 250
            and s["scenario"] == r["scenario"]
            and s["policy"] == r["policy"]
        ]
        r["first5OK"] = sum(s["ok"] for s in peaks) if peaks else None
        r["first5Sent"] = sum(s["sent"] for s in peaks) if peaks else None
    for policy in protocol.ARMS:
        rows = [r for r in tables["scores"] if r["phase"] == "paired" and r["policy"] == policy]
        for rep in [1, 2, 3, 4, 5, "all"]:
            subset = [r for r in rows if rep == "all" or r["rep"] == rep]
            high = [r for r in subset if r["rate"] == 250]
            totals = {k: sum(r[k] for r in subset) for k in ("sent", "ok", "mvcc", "missing", "late")}
            tables["totals"].append(
                dict(
                    policy=policy,
                    rep=rep,
                    **totals,
                    okPct=100 * totals["ok"] / totals["sent"],
                    highOK=sum(r["ok"] for r in high),
                    highSent=sum(r["sent"] for r in high),
                    pass995=sum(r["okPct"] >= 99.5 for r in high),
                    pass999=sum(r["okPct"] >= 99.9 for r in high),
                    worstHighPct=min(r["okPct"] for r in high),
                    blocksPerK=sum(r["blocksPerK"] * r["sent"] for r in subset) / totals["sent"],
                    bytesPerK=sum(r["bytesPerK"] * r["sent"] for r in subset) / totals["sent"],
                )
            )


def add_lag_summary(tables):
    # Use height samples beyond the scoring window to show any continuing drain.
    for r in tables["scores"]:
        if r["scenario"] != "fall" or r["rate"] != 100:
            continue
        i = r["trial"]
        measures = [s for s in tables["lag"] if s["trial"] == i]
        window = [s for s in measures if 0 <= s["sinceDropMs"] < 15000]
        after = [s for s in measures if s["sinceDropMs"] >= 15000]
        local = next((q for q in tables["recovery"] if q["trial"] == i and q["rate"] == 100), {})
        tables["fall"].append(
            dict(
                trial=i,
                policy=r["policy"],
                rep=r["rep"],
                p95=r["p95"],
                ok=r["ok"],
                mvcc=r["mvcc"],
                missing=r["missing"],
                late=r["late"],
                lagDuring=max((s["lag"] for s in window), default=None),
                lagAfter=max((s["lag"] for s in after), default=None),
                **{
                    k: local.get(k) for k in ("cuts", "idle", "single", "meanSize", "maxPauseMs", "gaps400")
                },
            )
        )


def verify(dest=DEST, write=False):
    return common.verify(
        dest, write, protocol=protocol, analyze_trial=analyze_trial, summarize_tables=summarize_tables
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--export", type=Path)
    parser.add_argument("--dest", type=Path, default=DEST)
    args = parser.parse_args()
    if args.export:
        common.export(args.export, args.dest, protocol)
    verify(args.dest, write=bool(args.export))
