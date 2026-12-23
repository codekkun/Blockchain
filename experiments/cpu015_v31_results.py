"""Re-audit the matched W1 campaign or replay its published transaction evidence."""

import argparse
import gzip
import json
import statistics
from collections import Counter
from pathlib import Path

import cpu015 as baseline
import cpu015_results as core
import cpu015_v31 as protocol
import policy_observer
from audit import percentile, read, require
from cpu015_v31 import ARMS, DEST, LOCAL, STUDY
from local_results import check_table
from local_v21 import validate_cuts
from report import verified
from run import RUNS, save, trial_dir

SCENES = [f"T{r:03}" for r in protocol.RATES] + ["rise-fall"]
PHASES = ("low", "peak", "return")
MEDIAN = (
    "actual",
    "total",
    "steady",
    "valid",
    "all_delay",
    "drain_s",
    "coverage",
    "pending",
    "peak",
    "sent_throttled",
    "valid_1s",
    "switches",
    "missing",
    "mvcc_cross",
    "p95_ms",
    "timeout",
    "last_block_size",
)


def write_batch(raw, dest, number):
    group = list(protocol.batches())[number]
    folder = raw / f"{STUDY}-{number:02}"
    info = read(folder / "manifest.json")
    require(
        not info["dirty"] and info["backend"] == "compose" and read(folder / "plan.json") == group,
        "Unfrozen study or wrong schedule",
    )
    audit = protocol.tables(folder, verified(folder))
    machine = {k: info[k] for k in ("git", "created", "docker", "host", "node", "python", "sha256")}
    machine["images"] = {r["Repository"] + ":" + r["Tag"]: r["ID"] for r in json.loads(info["images"])}
    machine["chain"] = audit["heights"]
    machine.update(columns=core.COLUMNS, plan=group, profile=baseline.PROFILE)
    path = dest / f"batch-{number:02}.jsonl.gz"
    with (
        path.with_suffix(".tmp").open("wb") as f,
        gzip.GzipFile(filename="", mode="wb", fileobj=f, mtime=0) as z,
    ):
        for j, t in enumerate(group, 1):
            out = trial_dir(folder, j, t)
            orderer = read(out / "orderer.json")
            require(machine.setdefault("orderer", orderer) == orderer, "Mixed binary")
            require(read(out / "profile.json") == baseline.PROFILE, "Changed CPU profile")
            origin = machine["chain"][j - 1].pop("origin")
            data = core.package(out, t, origin)
            switches = read(out / "switches.json")
            data["decisions"] = []
            if t.get("live"):
                decisions = policy_observer.verify(out, t, origin, switches)
                for d in decisions:
                    d["tick"] -= origin
                    d["end"] -= origin
                data["decisions"] = decisions
            for e in switches:
                for k in ("decision", "command", "returned", "effective"):
                    e[k] -= origin
            data["events"] = switches
            z.write((json.dumps(data, separators=(",", ":")) + "\n").encode("ascii"))
    path.with_suffix(".tmp").replace(path)
    save(dest / f"batch-{number:02}.json", machine)


def phase_rows(t, tx):
    """Cohorts use the original synchronized worker quotas. Time windows use actual commits."""
    seq = lo = 0
    for phase, (seconds, rate) in zip(PHASES, t["stages"], strict=True):
        last = seq + seconds * rate // 10
        hi = lo + seconds * 1000
        group = [r for r in tx if seq < r["seq"] <= last]
        require(len(group) == seconds * rate, "Phase size mismatch")
        confirmed = [r["final"] - r["sent"] for r in group if r["confirmed"]]
        timely = sum(r["code"] == 0 and r["confirmed"] and r["final"] - r["sent"] <= 1000 for r in group)
        yield {
            "phase": phase,
            "target": rate,
            "sent": len(group),
            "commit_tps": sum(lo <= r["commit"] < hi for r in tx) / seconds,
            "earlier": sum(lo <= r["commit"] < hi and r["seq"] <= seq for r in tx),
            "delay_s": statistics.mean(confirmed) / 1000 if confirmed else None,
            "p95_ms": percentile(confirmed, 95),
            "coverage": len(confirmed) / len(group),
            "valid": sum(r["code"] == 0 for r in group),
            "valid_1s": timely,
            "valid_1s_tps": timely / seconds,
            "missing": sum(r["code"] < 0 for r in group),
            "pending": sum(r["sent"] < hi <= r["final"] for r in tx),
        }
        seq, lo = last, hi


def controller(meta, t, cuts, sizes):
    events = []
    changes = validate_cuts(cuts, sizes, t, events)
    require(
        cuts[0]["targets"][0] == 10 and all(not any(c["delays"]) for c in cuts),
        "Wrong initial target or idle timer",
    )
    why = Counter(c["reason"] for c in cuts)
    first = cuts[0]["arrivals"][0]
    return dict(
        **meta,
        changes=len(changes),
        restarts=len(events),
        first_up_ms=(changes[0][0] - first) / 1e6 if changes else None,
        switches_ms="|".join(f"{stamp / 1e6:.1f}:{50 if high else 10}" for stamp, high in changes),
        blocks=len(cuts),
        idle=why["idle"],
        local10=why["local10"],
        max50=why["max"],
        timeout=why["timeout"],
        single=sum(n == 1 for n in sizes.values()),
        last_reason=cuts[-1]["reason"],
        last_size=len(cuts[-1]["arrivals"]),
        last_wait_ms=(cuts[-1]["at"] - cuts[-1]["arrivals"][0]) / 1e6,
        pause_ms=sum(sum(c["stalls"]) for c in cuts) / 1e6,
    )


def replay(dest, number, outputs):
    machine = read(dest / f"batch-{number:02}.json")
    plan = list(protocol.batches())[number]
    require(
        machine["plan"] == plan
        and machine["profile"] == baseline.PROFILE
        and machine["columns"] == core.COLUMNS,
        "Deployment changed",
    )
    latest = {}
    prior = None
    results = []
    with gzip.open(dest / f"batch-{number:02}.jsonl.gz", "rt", encoding="ascii") as f:
        for t, h in zip(plan, machine["chain"], strict=True):
            data = json.loads(next(f))
            require(
                data["policy"] == t["policy"]
                and data["scenario"] == t["scenario"]
                and machine["orderer"]["mode"] == t["cutter"]
                and t["count"] == h["count"]
                and h["timeout"] == "4s",
                "Unexpected arm",
            )
            if prior:
                reset = int(prior["finalCount"] != t["count"])
                require(
                    prior["endHeight"] + reset == h["startHeight"]
                    and (reset or prior["endBlockHash"] == h["startBlockHash"]),
                    "Ledger boundary",
                )
            prior = h
            tx = [dict(zip(core.COLUMNS, x, strict=True)) for x in data["tx"]]
            events = data["events"]
            require(h["finalCount"] == (events[-1]["count"] if events else t["count"]), "Final readback")
            sizes, same, cross = core.replay_ledger(t, tx, h, latest, events)
            score, windows = baseline.metrics(t, tx, data["cpu"], None)
            require(score["mvcc_n"] == same + cross, "Conflict replay mismatch")
            core.diagnostics(score, tx, same, cross, windows, data)
            meta = {"batch": number, "rep": t["rep"], "policy": t["policy"], "scenario": t["scenario"]}
            score.update(
                batch=number,
                rep=t["rep"],
                seed=t["seed"],
                switches=len(events),
                steady=sum(w["committed"] for w in windows[1:]) / 50
                if t["scenario"].startswith("T") and t["rep"]
                else None,
                last_block_size=sizes[max(sizes)],
                last_commit_gap_ms=max(r["commit"] for r in tx) - max(r["sent"] for r in tx),
            )
            if not t["rep"] or t["scenario"] == "preheat":
                outputs["excluded"].append(score)
            else:
                results.append(score)
                outputs["windows"].extend(dict(batch=number, rep=t["rep"], **w) for w in windows)
                if t["scenario"] == "rise-fall":
                    outputs["phases"].extend(dict(**meta, **row) for row in phase_rows(t, tx))
            if t["policy"] == LOCAL:
                outputs["controller"].append(controller(meta, t, data["cuts"], sizes))
            else:
                require(not data["cuts"], "Unexpected custom cutter")
            if t.get("live"):
                ds = data["decisions"]
                require(ds, "Missing policy history")
                policy_observer.replay(ds, events, 0)
                for d in ds:
                    require(
                        d["match"] == all(d["values"][k] == v for k, v in d["recomputed"].items()),
                        "Observer replay mismatch",
                    )
                outputs["observer"].append(
                    dict(
                        **meta,
                        ticks=len(ds),
                        busy=sum(d["busy"] for d in ds),
                        skipped=sum(not d["ok"] for d in ds),
                        late=sum(not d["match"] for d in ds),
                    )
                )
                for e in events:
                    outputs["config"].append(
                        dict(
                            **meta,
                            count=e["count"],
                            block=e["block"],
                            decision_ms=e["decision"],
                            effective_ms=e["effective"],
                            apply_ms=e["effective"] - e["decision"],
                            readback_ms=e["returned"] - e["decision"],
                        )
                    )
            else:
                require(not events and not data["decisions"], "Online changes in fixed deployment")
        require(not f.read(), "Unexpected extra trials")
    protocol.classify_by_rate(results)
    outputs["scores"].extend(results)
    return machine


def middle(rows, key):
    data = [r[key] for r in rows if r[key] is not None]
    return statistics.median(data) if data else None


def summarize(outputs):
    rows = outputs["scores"]
    require(len(rows) == 96 and sum(r["sent"] for r in rows) == 966000, "Incomplete campaign")
    index = {(r["scenario"], r["policy"], r["rep"]): r for r in rows}
    for scene in SCENES:
        for p in ARMS:
            triple = [index[scene, p, i] for i in range(1, 4)]
            labels = Counter(r["label"] for r in triple)
            outputs["groups"].append(
                dict(
                    scenario=scene,
                    policy=p,
                    sent_sum=sum(r["sent"] for r in triple),
                    valid_sum=sum(r["valid_n"] for r in triple),
                    valid_1s_sum=sum(r["valid_1s"] for r in triple),
                    missing_sum=sum(r["missing"] for r in triple),
                    **{k: middle(triple, k) for k in MEDIAN},
                    tracking=labels["TRACKING"],
                    invalid=labels["INVALID"],
                    candidate=labels["OVERLOAD_CANDIDATE"],
                    uncertain=labels["UNCERTAIN"],
                    incomplete=sum(r["missing"] > 0 for r in triple),
                    delay_min=min(
                        (r["all_delay"] for r in triple if r["all_delay"] is not None), default=None
                    ),
                    delay_max=max(
                        (r["all_delay"] for r in triple if r["all_delay"] is not None), default=None
                    ),
                    total_min=min(r["total"] for r in triple),
                    total_max=max(r["total"] for r in triple),
                )
            )
        for rep in (1, 2, 3):
            local = index[scene, LOCAL, rep]
            for p in ARMS:
                if p == LOCAL:
                    continue
                base = index[scene, p, rep]
                require(
                    local["seed"] == base["seed"] and local["sent"] == base["sent"], "Unmatched conditions"
                )
                outputs["pairs"].append(
                    {
                        "scenario": scene,
                        "rep": rep,
                        "baseline": p,
                        "diagnostic": "INVALID" in (local["label"], base["label"])
                        or bool(local["missing"] or base["missing"]),
                        "total_pct": 100 * (local["total"] / base["total"] - 1),
                        "valid_gain": local["valid"] - base["valid"],
                        "delay_ms": (local["all_delay"] - base["all_delay"]) * 1000
                        if local["all_delay"] is not None and base["all_delay"] is not None
                        else None,
                        "valid_1s_gain": local["valid_1s"] - base["valid_1s"],
                    }
                )
    for phase in PHASES:
        for p in ARMS:
            g = [r for r in outputs["phases"] if r["policy"] == p and r["phase"] == phase]
            require(len(g) == 3, "Missing dynamic phase")
            outputs["dynamic"].append(
                dict(
                    phase=phase,
                    policy=p,
                    sent_sum=sum(r["sent"] for r in g),
                    valid_1s_sum=sum(r["valid_1s"] for r in g),
                    **{
                        k: middle(g, k)
                        for k in (
                            "commit_tps",
                            "earlier",
                            "delay_s",
                            "p95_ms",
                            "coverage",
                            "valid",
                            "valid_1s",
                            "valid_1s_tps",
                            "missing",
                            "pending",
                        )
                    },
                )
            )


def verify(dest, write=False):
    out = {
        key: []
        for key in (
            "scores",
            "excluded",
            "windows",
            "phases",
            "controller",
            "config",
            "observer",
            "groups",
            "pairs",
            "dynamic",
        )
    }
    machines = [replay(dest, i, out) for i in range(14)]
    require(len({m["git"] for m in machines[1:13]}) == 1, "Inconsistent formal revisions")
    for cutter in ("official", "rate31"):
        require(
            len({m["orderer"]["binary"] for m in machines if m["orderer"]["mode"] == cutter}) == 1,
            "Binary changed",
        )
    summarize(out)
    for name, rows in out.items():
        check_table(dest, name, rows, write)
    import plot_cpu015_v31 as figures

    for name, chart in [("sweep", figures.sweep(out)), ("dynamic", figures.dynamic(out))]:
        path = dest / (name + ".svg")
        if write:
            path.write_bytes(chart.encode("utf8"))
        else:
            require(path.read_text(encoding="utf8") == chart, f"{name} changed")
    print(
        "Verified",
        len(out["scores"]),
        "formal trials,",
        sum(x["sent"] for x in out["scores"]),
        "requests,",
        sum(r["blocks"] for r in out["controller"]),
        "replayed cuts including pilots",
    )
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw", type=Path, default=RUNS)
    parser.add_argument("--dest", type=Path, default=DEST)
    parser.add_argument("--export", action="store_true")
    parser.add_argument("--batch", type=int, choices=range(14))
    parser.add_argument("--tables", action="store_true")
    a = parser.parse_args()
    if a.batch is not None and not a.export:
        parser.error("--batch requires --export")
    if a.export:
        a.dest.mkdir(exist_ok=True, parents=True)
        for i in range(14) if a.batch is None else [a.batch]:
            write_batch(a.raw, a.dest, i)
    if a.batch is None:
        verify(a.dest, a.export or a.tables)
