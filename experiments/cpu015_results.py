"""Publish the audited W1 sweep and reproduce every reported table without Docker."""

import argparse
import csv
import gzip
import json
from collections import Counter
from pathlib import Path

from audit import percentile, read, records, require
from cpu015 import (
    ARMS,
    DEST,
    LOCAL,
    PROFILE,
    STUDY,
    batches,
    metrics,
    read_tx,
    samples,
    tables,
)
from local_results import check_table
from local_v21 import validate_cuts
from report import verified
from run import RUNS, save, trial_dir
from versions import check_version

COLUMNS = [
    "worker",
    "seq",
    "sent",
    "final",
    "commit",
    "code",
    "height",
    "confirmed",
    "timeout",
    "mismatch",
    "index",
    "readBlock",
    "readIndex",
]


def package(out, t, origin):
    blocks = {(x["height"], x["txid"]): x for x in records(out / "blocks.jsonl") if "txid" in x}
    # read_tx follows the raw join order; block identity is resolved before dropping IDs.
    with (out / "joined.csv").open(encoding="utf8") as f:
        joined = list(csv.DictReader(f))
    tx = []
    for row, raw in zip(read_tx(out), joined, strict=True):
        row["mismatch"] = int(raw["endorsementMismatch"] == "True")
        block = blocks.pop((row["height"], raw["txid"]), {})
        for key in ("index", "readBlock", "readIndex"):
            row[key] = block.get(key, -1)
        for key in ("sent", "final", "commit"):
            if row[key] != -1:
                row[key] -= origin
        tx.append([row[k] for k in COLUMNS])
    require(not blocks, "Ledger rows without a client")
    cpu = samples(out)
    for r in cpu:
        r["time"] -= origin
    cuts = []
    if t["cutter"] in ("rate3", "rate31"):
        for c in records(out / "cuts.jsonl"):
            c["at"] -= origin * 10**6
            c["arrivals"] = [a - origin * 10**6 for a in c["arrivals"]]
            cuts.append(c)
    return {"policy": t["policy"], "scenario": t["scenario"], "tx": tx, "cpu": cpu, "cuts": cuts}


def export(raw, dest):
    dest.mkdir(parents=True, exist_ok=True)
    machines = []
    with (
        (dest / "evidence.jsonl.gz").open("wb") as f,
        gzip.GzipFile(filename="", mode="wb", fileobj=f, mtime=0) as z,
    ):
        for i, group in enumerate(batches(), 1):
            folder = raw / f"{STUDY}-{i:02}"
            require(read(folder / "plan.json") == group, "Mixed plans")
            info = read(folder / "manifest.json")
            require(not info["dirty"] and info["backend"] == "compose", "Unfrozen study")
            audit = tables(folder, verified(folder))
            machine = {k: info[k] for k in ("git", "created", "docker", "host", "node", "python", "sha256")}
            machine["images"] = {
                r["Repository"] + ":" + r["Tag"]: r["ID"] for r in json.loads(info["images"])
            }
            machine["chain"] = audit["heights"]
            for j, t in enumerate(group, 1):
                out = trial_dir(folder, j, t)
                orderer = read(out / "orderer.json")
                require(machine.setdefault("orderer", orderer) == orderer, "Different Orderers")
                require(read(out / "profile.json") == PROFILE, "Wrong profile")
                origin = machine["chain"][j - 1].pop("origin")
                data = package(out, t, origin)
                z.write((json.dumps(data, separators=(",", ":")) + "\n").encode("ascii"))
            machines.append(machine)
    save(
        dest / "environment.json",
        {"plan": list(batches()), "profile": PROFILE, "columns": COLUMNS, "batches": machines},
    )


def replay_ledger(t, tx, h, latest, events=()):
    quota = sum(s * r for s, r in t["stages"]) // 10
    config = {e["block"]: e["count"] for e in events}
    require(
        len(config) == len(events) and all(h["startHeight"] <= b < h["endHeight"] for b in config),
        "Invalid configuration heights",
    )
    maximum = t["count"]
    require(
        {(r["worker"], r["seq"]) for r in tx} == {(w, j) for w in range(10) for j in range(1, quota + 1)},
        "Wrong worker quotas",
    )
    sizes = Counter()
    times = {}
    same = cross = 0
    for r in sorted(tx, key=lambda x: (x["height"], x["index"])):
        require(
            0 <= r["sent"] <= r["final"]
            and r["confirmed"] in (0, 1)
            and r["timeout"] in (0, 1)
            and r["confirmed"] + r["timeout"] <= 1,
            "Bad receipt",
        )
        b = r["height"]
        require(r["mismatch"] in (0, 1) and (not r["mismatch"] or b < 0), "Mismatched endorsement included")
        if b < 0:
            require(r["code"] == r["commit"] == b == -1 and not r["confirmed"], "Bad rejection")
            continue
        if not sizes[b]:
            maximum = config.get(b - 1, maximum)
        require(
            r["index"] == sizes[b] < maximum and r["commit"] == times.setdefault(b, r["commit"]),
            "Wrong position or commit time",
        )
        sizes[b] += 1
        key = f"org{r['seq'] % 10}"
        if key not in latest:
            require(
                t["scenario"] == "preheat" and 0 <= r["readBlock"] < h["startHeight"],
                "Missing initial state",
            )
            latest[key] = (r["readBlock"], r["readIndex"])
        if check_version(dict(org=key, **r), latest):
            if latest[key][0] == b:
                same += 1
            else:
                cross += 1
    require(
        list(sizes) == [i for i in range(h["startHeight"], h["endHeight"]) if i not in config]
        and len(latest) == 10,
        "Incomplete ledger",
    )
    return sizes, same, cross


def diagnostics(score, tx, same, cross, win, data):
    waves = {}
    for r in tx:
        waves.setdefault(r["seq"], set()).add(r["height"])
    complete = [heights for heights in waves.values() if -1 not in heights]
    score.update(
        mvcc_same=same,
        mvcc_cross=cross,
        first_lag_ms=min(r["sent"] for r in tx),
        total_from_origin=score["committed"] * 1000 / max(r["commit"] for r in tx),
        negative_commit=sum(0 <= r["commit"] < r["sent"] for r in tx),
        timeout_in_block=sum(r["timeout"] and r["code"] >= 0 for r in tx),
        timeout_valid=sum(r["timeout"] and r["code"] == 0 for r in tx),
        complete_waves=len(complete),
        split_waves=sum(len(heights) > 1 for heights in complete),
        p50_ms=percentile([r["final"] - r["sent"] for r in tx if r["confirmed"]], 50),
        mismatch=sum(r["mismatch"] for r in tx),
        valid_1s=sum(r["code"] == 0 and r["confirmed"] and r["final"] - r["sent"] <= 1000 for r in tx),
        p95_ms=percentile([r["final"] - r["sent"] for r in tx if r["confirmed"]], 95),
        sent_cpu=sum(w["cores"] * w["sample_ms"] for w in win) / sum(w["sample_ms"] for w in win),
        sent_throttled=sum(w["throttled"] for w in win) / sum(w["periods"] for w in win),
        min_ram_mib=min(r["ram"] for r in data["cpu"]) / 2**20,
        min_free_gib=min(r["free"] for r in data["cpu"]) / 2**30,
    )


def verify(dest, write=False):
    env = read(dest / "environment.json")
    plan = list(batches())
    machines = env["batches"]
    require(
        env["columns"] == COLUMNS and env["plan"] == plan and env["profile"] == PROFILE,
        "Unexpected protocol",
    )
    require(len({m["git"] for m in machines}) == 1 and len(machines) == 3, "Mixed revisions")
    require(machines[0]["orderer"] == machines[-1]["orderer"] != machines[1]["orderer"], "Wrong Orderers")
    results, windows, controllers = [], [], []
    with gzip.open(dest / "evidence.jsonl.gz", "rt", encoding="ascii") as f:
        for group, m in zip(plan, machines, strict=True):
            previous = prior = None
            latest = {}
            for t, h in zip(group, m["chain"], strict=True):
                data = json.loads(next(f))
                require(
                    data["policy"] == t["policy"]
                    and data["scenario"] == t["scenario"]
                    and t["cutter"] == m["orderer"]["mode"]
                    and t["count"] == h["count"]
                    and h["timeout"] == "4s",
                    "Unexpected deployment",
                )
                if prior:
                    require(
                        prior["endHeight"] == h["startHeight"]
                        and prior["endBlockHash"] == h["startBlockHash"],
                        "Discontinuous chain",
                    )
                prior = h
                tx = [dict(zip(COLUMNS, x, strict=True)) for x in data["tx"]]
                sizes, same, cross = replay_ledger(t, tx, h, latest)
                score, win = metrics(t, tx, data["cpu"], previous)
                require(score["mvcc_n"] == same + cross, "Conflict replay mismatch")
                previous = score["delay"] if score["label"] not in ("INVALID", "PREHEAT") else None
                diagnostics(score, tx, same, cross, win, data)
                results.append(score)
                windows.extend(win)
                cuts = data["cuts"]
                if t["policy"] == LOCAL:
                    events = []
                    changes = validate_cuts(cuts, sizes, t, events)
                    reasons = Counter(c["reason"] for c in cuts)
                    first = cuts[0]["arrivals"][0]
                    require(cuts[0]["targets"][0] == 10, "Unexpected initial cutter state")
                    controllers.append(
                        {
                            "scenario": t["scenario"],
                            "target": score["target"],
                            "blocks": len(cuts),
                            "mean_size": score["mean_size"],
                            "changes": len(changes),
                            "restarts": len(events),
                            "first_up_ms": (changes[0][0] - first) / 1e6 if changes else None,
                            "last_reason": cuts[-1]["reason"],
                            "last_size": len(cuts[-1]["arrivals"]),
                            "last_wait_ms": (cuts[-1]["at"] - cuts[-1]["arrivals"][0]) / 1e6,
                            "high_tx": sum(n == 50 for c in cuts for n in c["targets"]),
                            "idle": reasons["idle"],
                            "local10": reasons["local10"],
                            "max50": reasons["max"],
                            "timeout": reasons["timeout"],
                            "single": sum(n == 1 for n in sizes.values()),
                            "pause_ms": sum(sum(c["stalls"]) for c in cuts) / 1e6,
                        }
                    )
                else:
                    require(not cuts, "Fixed arm produced local decisions")
        require(not f.read(), "Surplus trials")
    scored = [r for r in results if r["scenario"] != "preheat"]
    check_table(dest, "scores", scored, write)
    check_table(dest, "preheat", [r for r in results if r["scenario"] == "preheat"], write)
    check_table(dest, "windows", windows, write)
    check_table(dest, "controller", controllers, write)
    pairs = []
    for r in scored:
        if r["policy"] != LOCAL:
            continue
        for base in (v for v in scored if v["target"] == r["target"] and v["policy"] != LOCAL):
            pairs.append(
                {
                    "target": r["target"],
                    "baseline": base["policy"],
                    "diagnostic": "INVALID" in (r["label"], base["label"]),
                    "total_pct": 100 * (r["total"] / base["total"] - 1),
                    "valid_pct": 100 * (r["valid"] / base["valid"] - 1),
                    "delay_ms": 1000 * (r["all_delay"] - base["all_delay"])
                    if r["all_delay"] is not None and base["all_delay"] is not None
                    else None,
                    "coverage_pp": 100 * (r["coverage"] - base["coverage"]),
                    "drain_s": r["drain_s"] - base["drain_s"],
                }
            )
    check_table(dest, "comparisons", pairs, write)
    print(
        f"Verified {len(scored)} scored trials, {sum(r['sent'] for r in scored)} requests, "
        f"{sum(c['blocks'] for c in controllers)} local cuts including preheat"
    )
    return scored


def plot(rows):
    from math import ceil, log10

    from plot_local_rate import BLUE, GOLD, LIGHT, MUTED, TEAL, Figure

    fig = Figure("W1 同步轮询   /   Orderer 0.15 核，统一超时 4 秒", 736)
    fig.label(32, 77, "每个点独立发压 40 秒，吞吐计入排空。确认均值只统计收到确定回执的请求。", 15, MUTED)
    palette = [GOLD, TEAL, BLUE]
    for j, (name, color) in enumerate(zip(("固定 10", "Rate-V3-50", "固定 50"), palette)):
        x = 676 + 145 * j
        fig.line(x, 41, x + 24, 41, color)
        fig.label(x + 30, 46, name, 15, color, weight=600)

    def mark(j, x, y, color):
        if j == 0:
            fig.parts.append(f'<rect x="{x - 5}" y="{y - 5}" width="10" height="10" fill="{color}"/>')
        if j == 1:
            fig.parts.append(
                f'<circle cx="{x}" cy="{y}" r="5" fill="white" stroke="{color}" stroke-width="2.5"/>'
            )
        if j == 2:
            fig.parts.append(f'<path d="M{x},{y - 6} l6,11 h-12 z" fill="{color}"/>')

    def panel(x, y, title, values, step):
        fig.label(x - 45, y, title, 18, weight=600)
        y += 228
        ticks = [step * i for i in range(5)] if step else [0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 25, 50]

        def height(value):
            ratio = value / (step * 4) if step else log10(value / 0.05) / 3
            require(0 <= ratio <= 1, "Point outside plot range")
            return round(y - 196 * ratio, 2)

        for tick in ticks:
            v = height(tick)
            fig.line(x, v, x + 440, v, LIGHT)
            fig.label(x - 11, v + 5, f"{tick:g}", 13, MUTED, "end")
        rates = sorted({r["target"] for r in rows})
        for i, rate in enumerate(rates):
            fig.label(x + 88 * i, y + 23, rate, 14, MUTED, "middle")
        for j in (2, 0, 1):
            color = palette[j]
            previous = None
            for i, rate in enumerate(rates):
                r = next(row for row in rows if row["policy"] == ARMS[j] and row["target"] == rate)
                value = values(r)
                if value is None:
                    previous = None
                    continue
                xx = x + 88 * i
                yy = height(value)
                if previous:
                    fig.parts.append(
                        f'<line x1="{previous[0]}" y1="{previous[1]}" x2="{xx}" y2="{yy}" '
                        f'stroke="{color}" stroke-width="2.2" stroke-dasharray="{("none", "none", "5 4")[j]}"/>'
                    )
                mark(j, xx, yy, color)
                previous = xx, yy

    panel(88, 124, "全程总进块 TPS   ·   包含冲突交易", lambda r: r["total"], 80)
    panel(636, 124, "平均确认延迟（秒）   ·   对数刻度", lambda r: r["all_delay"], None)
    valid = max(r["valid"] for r in rows)
    panel(88, 416, "全程有效 TPS   ·   成功登记", lambda r: r["valid"], ceil(valid / 4))
    panel(636, 416, "发压期 Orderer 限流周期比例（%）", lambda r: 100 * r["sent_throttled"], 25)
    fig.label(
        560,
        711,
        "横轴为目标发送 TPS    ·    每档每种配置仅 1 次    ·    200–300 TPS 存在背书失败，仅作诊断",
        15,
        MUTED,
        "middle",
    )
    return fig.svg()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--export", action="store_true", help="Re-audit original runs and replace published data"
    )
    parser.add_argument("--raw", type=Path, default=RUNS)
    parser.add_argument("--dest", type=Path, default=DEST)
    args = parser.parse_args()
    if args.export:
        export(args.raw, args.dest)
    scores = verify(args.dest, args.export)
    chart = args.dest / "sweep.svg"
    if args.export:
        chart.write_bytes(plot(scores).encode("utf8"))
    else:
        require(chart.read_text(encoding="utf8") == plot(scores), "Chart differs from scores")
