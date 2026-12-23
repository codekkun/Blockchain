"""Export audited Local-Rate V2 batches, then replay compact evidence offline."""

import argparse
import gzip
import json
from collections import Counter, defaultdict
from itertools import pairwise
from pathlib import Path
from statistics import mean, median

import local_v2
import replay_study as compact
from audit import read, records, require
from compare_study import table
from dynamic_stats import replay_batch
from local_results import check_table, outcomes, phases, tidy
from local_v2 import ARMS, DEST, offline, validate_cuts
from report import verified
from run import save, trial_dir
from rush_results import score as rush_score

NODES = ("orderer", "peer1", "peer2")


def export(raw, dest, protocol=local_v2):
    """Only retain relative clocks, CPU counters, block sizes and cutter telemetry."""
    dest.mkdir(parents=True, exist_ok=True)
    trials, heights, machines, schedule = [], [], {}, []
    with (
        (dest / "telemetry.jsonl.gz").open("wb") as fp,
        gzip.GzipFile(filename="", mode="wb", fileobj=fp, mtime=0, compresslevel=6) as gz,
    ):
        for j, plan in enumerate(protocol.batches(), 1):
            folder = raw / f"{protocol.STUDY}-{j:02d}"
            require(folder.resolve().parent == raw.resolve(), "Batch outside raw root")
            require(read(folder / "plan.json") == plan, "Schedule mismatch")
            info = read(folder / "manifest.json")
            require(info["backend"] == "compose" and not info["dirty"], "Unfrozen study")
            rows = verified(folder)
            protocol.validate_batch(folder, rows)
            machine = {
                k: info[k]
                for k in (
                    "backend",
                    "docker",
                    "git",
                    "dirty",
                    "host",
                    "node",
                    "python",
                    "created",
                    "sha256",
                )
            }
            machine["images"] = {
                r["Repository"] + ":" + r["Tag"]: r["ID"] for r in json.loads(info["images"])
            }
            machines[folder.name] = machine
            for k, (trial, row, h) in enumerate(zip(plan, rows, replay_batch(folder, rows)), 1):
                i = len(trials) + 1
                out = trial_dir(folder, k, trial)
                orderer = read(out / "orderer.json")
                require(machine.setdefault("orderer", orderer) == orderer, "Orderer changed")
                origin = h.pop("origin")
                begin = origin + trial["warmup"] * 1000
                heights.append(h)
                row.pop("rate")
                trials.append(tidy(dict(row, batch=folder.name, trial=i, cutter=trial["cutter"])))
                schedule.append(trial)
                cuts = []
                if trial["cutter"] in ("rate", "rate2", "rate30", "rate50"):
                    for c in records(out / "cuts.jsonl"):
                        c["at"] -= origin * 1_000_000
                        c["arrivals"] = [t - origin * 1_000_000 for t in c["arrivals"]]
                        cuts.append(c)
                sizes = [
                    [r["height"], r["blockBytes"]] for r in records(out / "blocks.jsonl") if r["index"] == 0
                ]
                samples = list(records(out / "resources.jsonl"))
                cpu = [
                    [r["time"] - begin, *(r[n]["process_cpu_seconds_total"] for n in NODES)]
                    for r in samples
                ]
                heights_key = "ledger_blockchain_height"
                lag = [
                    max(0, int(r["orderer"][heights_key] - min(r[p][heights_key] for p in NODES[1:])))
                    for r in samples
                ]
                require(max(lag) == row["peakLagBlocks"], "Ledger lag mismatch")
                entry = {"trial": i, "bytes": sizes, "cpu": cpu, "lag": lag, "cuts": cuts}
                gz.write((json.dumps(entry, separators=(",", ":")) + "\n").encode("ascii"))
    save(dest / "environment.json", {"plan": schedule, "batches": machines})
    check_table(dest, "trials", trials, True)
    check_table(dest, "heights", heights, True)
    compact.export(dest / "transactions.csv.gz", raw, trials)


def spans(t):
    if t["scenario"] == "fall":
        # 125 warmup requests per worker and a 20-request continuation.
        return [(0, 15000, 126, 500, 250), (15000, 30000, 501, 650, 100)]
    return phases(t)


def cpu_stats(cpu, windows):
    seconds = 0
    used = Counter()
    for left, right in windows:
        samples = [s for s in cpu if left <= s[0] < right]
        if len(samples) < 2:
            continue
        seconds += (samples[-1][0] - samples[0][0]) / 1000
        for j, key in enumerate(NODES, 1):
            used[key] += samples[-1][j] - samples[0][j]
    return dict(
        cpuSecondsObserved=seconds,
        **{key + "Cores": used[key] / seconds if seconds else None for key in NODES},
    )


def controller_stats(windows, edges, cuts, offset):
    def inside(t):
        return any(a <= t < b for a, b in windows)

    entries = [
        (p, target, d)
        for c in cuts
        for t, p, target, d in zip(c["arrivals"], c["inflight"], c["targets"], c["delays"])
        if inside(t / 1e6 - offset)
    ]
    local = [c for c in cuts if inside(c["at"] / 1e6 - offset)]
    flips = [x for x, state in edges if inside(x)]
    intervals = list(
        zip([x for x, state in edges if state], [x for x, state in edges if not state] + [float("inf")])
    )
    held = sum(max(0, min(b, right) - max(a, left)) for left, right in windows for a, b in intervals)
    return {
        "changes": len(flips),
        "highTimePct": 100 * held / sum(b - a for a, b in windows),
        "entries": len(entries),
        "peakInflight": max((p for p, _, _ in entries), default=0),
        "inflight2": sum(p >= 2 for p, _, _ in entries),
        "highInflight2": sum(p >= 2 and n >= 20 for p, n, _ in entries),
        "targetMean": mean(n for _, n, _ in entries) if entries else None,
        "sparse3": sum(d == 3 for _, _, d in entries),
        "cuts": len(local),
        "cutSingle": sum(len(c["arrivals"]) == 1 for c in local),
        "fillCuts": sum(c["reason"] == "fill" for c in local),
        "cutMean": mean(len(c["arrivals"]) for c in local) if local else None,
    }


def pressure_rows(base, cuts, offset):
    """When the Raft guard applied, did this block actually reach the upper bound?"""
    for c in cuts:
        indices = [j for j, (p, n) in enumerate(zip(c["inflight"], c["targets"])) if p >= 2 and n == 50]
        if indices:
            yield dict(
                **base,
                height=c["height"],
                hits=len(indices),
                firstHitMs=c["arrivals"][indices[0]] / 1e6 - offset,
                cutMs=c["at"] / 1e6 - offset,
                reason=c["reason"],
                lastTarget=c["targets"][-1],
                size=len(c["arrivals"]),
            )


def summarize(i, trial, data, telemetry, tables, *, analyze_trial=None):
    base = {"trial": i, "rep": trial["rep"], "scenario": trial["scenario"], "policy": trial["policy"]}
    if "diagnostic" in trial:
        base["phase"] = "diagnostic" if trial["diagnostic"] else "paired"
    sizes = Counter(r[7] for r in data if r[-1] is not None)
    commits = {r[7]: r[-2] for r in data if r[-1] is not None}
    sizes_bytes = dict(telemetry["bytes"])
    require(
        len(sizes_bytes) == len(telemetry["bytes"])
        and set(sizes_bytes) == set(sizes)
        and min(sizes_bytes.values()) > 0,
        "Missing or duplicate block sizes",
    )
    cuts, cpu = telemetry["cuts"], telemetry["cpu"]
    require(
        cpu
        and len(cpu) == len(telemetry["lag"])
        and all(
            0 < b[0] - a[0] <= 10000 and all(y >= x for x, y in zip(a[1:], b[1:])) for a, b in pairwise(cpu)
        ),
        "CPU samples changed",
    )
    offset = trial["warmup"] * 1000
    if analyze_trial is not None:
        trace = analyze_trial(base, trial, data, sizes, telemetry, tables)
    elif trial["cutter"] in ("rate", "rate2"):
        trace = validate_cuts(cuts, sizes, trial["parameters"])
    else:
        require(not cuts, "Unexpected telemetry")
        trace = []
    edges = [(ns / 1e6 - offset, high) for ns, high in trace]
    if edges:
        tables["transitions"].extend(dict(**base, atMs=t, high=state) for t, state in edges)
    if trial["cutter"] == "rate2":
        tables["pressure"].extend(pressure_rows(base, cuts, offset))
    tables["costs"].append(
        dict(
            **base,
            sent=len(data),
            blocks=len(sizes),
            blocksPerK=1000 * len(sizes) / len(data),
            blockBytes=sum(sizes_bytes.values()),
            bytesPerK=1000 * sum(sizes_bytes.values()) / len(data),
            entries=sum(len(c["arrivals"]) for c in cuts),
            inflight2=sum(p >= 2 for c in cuts for p in c["inflight"]),
            highInflight2=sum(
                p >= 2 and n >= 20 for c in cuts for p, n in zip(c["inflight"], c["targets"])
            ),
            maxInflight=max((max(c["inflight"]) for c in cuts), default=None),
        )
    )
    by_rate, windows = defaultdict(list), defaultdict(list)
    for left, right, first, last, rate in spans(trial):
        cohort = [r for r in data if first <= r[1] <= last]
        require(len(cohort) == (right - left) * rate // 1000, "Wrong cohort")
        by_rate[rate].extend(cohort)
        windows[rate].append((left, right))
        initial = any(
            a <= left < b
            for a, b in zip([x for x, s in edges if s], [x for x, s in edges if not s] + [float("inf")])
        )
        changes = [(x - left, s) for x, s in edges if left <= x < right]
        detect = next((d for d, s in changes if s == (rate == 250)), None)
        if initial == (rate == 250):
            detect = 0
        detail = dict(
            **base,
            startMs=left,
            endMs=right,
            rate=rate,
            outside=sum(not left <= r[2] < right for r in cohort),
            initialHigh=initial if cuts else None,
            firstCorrectMs=detect if cuts else None,
            changes=len(changes) if cuts else None,
            reversals=sum(s != (rate == 250) for _, s in changes) if cuts else None,
        )
        tables["segments"].append(dict(**detail, **outcomes(cohort)))
        if rate == 250:
            heads = [r for r in cohort if r[1] < first + 125]
            require(len(heads) == 1250, "Incomplete first five seconds")
            tables["peaks"].append(dict(**base, startMs=left, **outcomes(heads)))

    for rate, cohort in by_rate.items():
        win = windows[rate]

        def inside(t, periods=win):
            return any(a <= t < b for a, b in periods)

        duration = sum(b - a for a, b in win) / 1000
        n = len(cohort)
        blocks = [sizes[h] for h, ms in commits.items() if inside(ms)]
        # Split boundary blocks in proportion to the cohort's transaction count.
        shares = [1 / sizes[r[7]] for r in cohort if r[-1] is not None]
        cost = sum(sizes_bytes[r[7]] / sizes[r[7]] for r in cohort if r[-1] is not None)
        control = controller_stats(win, edges, cuts, offset)
        trial_stats = dict(
            **base,
            rate=rate,
            **outcomes(cohort),
            seconds=duration,
            sentTPS=sum(inside(r[2]) for r in data) / duration,
            blockTPS=sum(blocks) / duration,
            validTPS=sum(r[-1] == 0 and inside(r[-2]) for r in data) / duration,
            blocks=len(blocks),
            single=blocks.count(1),
            singlePct=100 * blocks.count(1) / len(blocks) if blocks else None,
            meanBlock=mean(blocks) if blocks else None,
            blocksPerK=1000 * sum(shares) / n,
            bytesPerK=1000 * cost / n,
            **cpu_stats(cpu, win),
            peakLagBlocks=max((l for s, l in zip(cpu, telemetry["lag"]) if inside(s[0])), default=None),
            **{k: v if cuts else None for k, v in control.items()},
        )
        if trial["scenario"] in ("sync", "stagger"):
            old = rush_score(data, [])
            require(
                old["lowP95" if rate == 20 else "highOK"] == trial_stats["p95" if rate == 20 else "ok"],
                "Rush cross-check",
            )
        tables["scores"].append(trial_stats)


def med(rows, key):
    values = [r[key] for r in rows if r[key] is not None]
    return median(values) if values else None


def aggregate(tables, references=None):
    if references is None:
        references = {
            "Off-10": ["Fixed-10"],
            "Off-50": ["Fixed-50-200ms"],
            "Sparse-3": ["Rate-V2"],
            "Rate-V2": [a for a in ARMS if a != "Rate-V2"],
        }
    groups = defaultdict(list)
    for r in tables["scores"]:
        if r.get("phase") == "diagnostic":
            continue
        groups[r["scenario"], r["rate"], r["policy"]].append(r)
    for (scene, rate, arm), rows in groups.items():
        reps = 3 if scene == "align" else 5
        require([r["rep"] for r in rows] == list(range(1, reps + 1)), "Incomplete pairing")
        keys = (
            "p95",
            "meanConfirmMs",
            "sentTPS",
            "blockTPS",
            "validTPS",
            "blocks",
            "singlePct",
            "meanBlock",
            "blocksPerK",
            "bytesPerK",
            "ordererCores",
            "peer1Cores",
            "peer2Cores",
            "changes",
            "highTimePct",
            "cutMean",
            "targetMean",
            "peakInflight",
        )
        totals = {
            k: sum(r[k] for r in rows)
            for k in ("sent", "success", "valid", "ok", "mvcc", "missing", "late")
        }
        tables["groups"].append(
            dict(
                scenario=scene,
                rate=rate,
                policy=arm,
                reps=reps,
                **{k: med(rows, k) for k in keys},
                **totals,
                okPct=100 * totals["ok"] / totals["sent"],
                minOKPct=min(r["okPct"] for r in rows),
                pass995=sum(r["okPct"] >= 99.5 for r in rows),
            )
        )
        for ref in references.get(arm, []):
            other = groups[scene, rate, ref]
            require(len(other) == len(rows), "Missing control")
            tag = {"scenario": scene, "rate": rate, "policy": arm, "reference": ref}
            diffs = []
            for r, s in zip(rows, other):
                require((r["rep"], r["sent"]) == (s["rep"], s["sent"]), "Pair mismatch")
                delta = {
                    k: r[k] - s[k] if None not in (r[k], s[k]) else None
                    for k in (
                        "p95",
                        "ok",
                        "okPct",
                        "meanConfirmMs",
                        "blocksPerK",
                        "bytesPerK",
                        "ordererCores",
                        "peer1Cores",
                        "peer2Cores",
                    )
                }
                diffs.append(delta)
                tables["pairs"].append(
                    dict(**tag, rep=r["rep"], trial=r["trial"], refTrial=s["trial"], **delta)
                )
            samples = [d["p95"] for d in diffs if d["p95"] is not None]
            tables["comparisons"].append(
                dict(
                    **tag,
                    pairs=len(samples),
                    faster=sum(x < 0 for x in samples),
                    tied=sum(x == 0 for x in samples),
                    p95Min=min(samples, default=None),
                    p95Max=max(samples, default=None),
                    **{k: med(diffs, k) for k in diffs[0]},
                )
            )


def verify(dest=DEST, write=False, *, protocol=local_v2, analyze_trial=None, summarize_tables=None):
    plan = list(protocol.batches())
    schedule = [(j, k, t) for j, b in enumerate(plan, 1) for k, t in enumerate(b, 1)]
    env = read(dest / "environment.json")
    trials = table(dest, "trials")
    require(env["plan"] == [t for _, _, t in schedule] and len(trials) == len(schedule), "Schedule changed")
    boundary = compact.index_heights(trials, table(dest, "heights"), env["batches"])
    quotas = [sum(s * r for s, r in t["stages"]) for _, _, t in schedule]
    tables = defaultdict(list)
    hashes = defaultdict(set)
    stream = compact.rows_from(dest / "transactions.csv.gz", len(schedule), quotas)
    prev = None
    with gzip.open(dest / "telemetry.jsonl.gz", "rt", encoding="ascii") as f:
        for i, data in enumerate(stream, 1):
            j, k, t = schedule[i - 1]
            row = trials[i - 1]
            require(
                row["batch"] == f"{protocol.STUDY}-{j:02d}" and row["label"] == trial_dir(dest, k, t).name,
                "Batch/order mismatch",
            )
            for key in ("scenario", "rep", "policy", "count", "timeout", "seed", "cutter", "mode"):
                require(str(t[key]) == row[key], f"Trial {i} differs in {key}")
            require(
                int(row["trial"]) == i
                and int(row["n"]) == len(data)
                and int(row["unknown"]) == int(row["switches"]) == 0,
                "Trial mismatch",
            )
            info = env["batches"][row["batch"]]
            require(info["orderer"]["mode"] == t["cutter"] and not info["dirty"], "Wrong deployment")
            hashes["official" if t["cutter"] == "official" else "custom"].add(info["orderer"]["binary"])
            h = boundary[row["batch"], row["label"]]
            if k == 1:
                latest = {}
            else:
                changed = int((prev["count"], prev["timeout"]) != (h["count"], h["timeout"]))
                require(
                    int(prev["endHeight"]) + changed == int(h["startHeight"])
                    and (changed or prev["endBlockHash"] == h["startBlockHash"]),
                    "Unexplained ledger gap",
                )
            prev = h
            require(int(h["stale"]) == int(row["mvcc"]), "MVCC mismatch")
            duration = sum(sec for sec, _ in t["stages"]) - t["warmup"]
            compact.replay(row, data, latest, h, [], {}, quota=len(data), duration=duration)
            entry = json.loads(next(f))
            require(
                entry["trial"] == i and max(entry["lag"]) == int(row["peakLagBlocks"]), "Telemetry mismatch"
            )
            summarize(i, t, data, entry, tables, analyze_trial=analyze_trial)
        require(next(f, None) is None, "Surplus telemetry")
    require(
        len(hashes) == 2
        and all(len(h) == 1 for h in hashes.values())
        and hashes["official"] != hashes["custom"],
        "Comparison binaries changed",
    )
    if summarize_tables is None:
        aggregate(tables)
        tables["offline"] = offline()
    else:
        summarize_tables(tables)
    for name, data in tables.items():
        check_table(dest, name, data, write)
    print(f"Verified {len(trials)} trials, {sum(quotas)} requests, {len(tables['pairs'])} phase pairs")
    return tables


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--export", type=Path, help="Regenerate from raw runs")
    parser.add_argument("--dest", type=Path, default=DEST)
    args = parser.parse_args()
    if args.export:
        export(args.export, args.dest)
    verify(args.dest, write=bool(args.export))
