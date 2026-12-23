"""Personal WSL/Linux lab. KUN's fixed-capacity runner is left untouched."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from algorithms.interface import new_trial, decide
import lab
import native
import run
from load import launch
from metrics import measure

CG = Path(os.environ.get("S2_CGROUP", "/dev/null"))
ORIGINAL = native.start


def apply_capacity(event):
    # At 0.15 cores a valid config may queue behind many transactions.
    # Allow for that delay, still require both the actual config and the
    # local Peer commit. Never retry by blindly submitting another update.
    def batch(count, timeout):
        result = lab.output(*lab.TOOLS, "batch", str(count), timeout, timeout=240)
        return int(json.loads(result)["block"])
    with patch.object(run, "batch", batch):
        return run.submit_config(event)


def start_limited(stack, name, argv, settings):
    # Move only the Orderer before exec. Its threads inherit this one CPU quota.
    if name == "orderer":
        argv = ["bash", "-ec", 'echo 0 > "$S2_CGROUP/cgroup.procs"; exec orderer']
    return ORIGINAL(stack, name, argv, settings)


def cpu():
    pid, = (CG / "cgroup.procs").read_text().split()
    if (Path("/proc") / pid / "comm").read_text().strip() != "orderer":
        raise RuntimeError("Unexpected process in the dedicated Orderer cgroup")
    if (CG / "cpu.max").read_text().strip() != "15000 100000" or (
            CG / "cpuset.cpus.effective").read_text().strip() != "2":
        raise RuntimeError("Quota drift")
    return {key: int(value) for key, value in
            (line.split() for line in (CG / "cpu.stat").read_text().splitlines())}


def guard():
    # A Windows launcher can also send a host-memory stop flag through the mount.
    flag = os.environ.get("S2_STOP")
    avail = int(re.search(r"MemAvailable:\s+(\d+)", Path("/proc/meminfo").read_text())[1])
    if avail < 600 * 1024 or shutil.disk_usage(lab.ROOT).free < 2 * 1024**3 or (flag and Path(flag).exists()):
        raise RuntimeError("Resource guard, inspect host before restarting")


def experiment(out, name, rate, seconds):
    out.mkdir()
    guard()
    policy = new_trial(name)
    if policy is None:
        raise ValueError(name)
    start = lab.status(lab.batch(10, "4s") + 1)
    run.save(out / "start.json", start)
    run.save(out / "clock.json", dict(source="org1-log-receipt", offsetMs=lab.OFFSET_MS))
    wall = lab.millis()
    print("starting", out.name, name, rate, seconds, start["height"])
    before = cpu()
    samples = [dict(t=lab.millis(), **before)]
    do_load(out, name, rate, seconds, policy, start["height"], samples)
    # A client may time out while Fabric continues to process its transaction.
    # Wait for the expected count, then independently match every ID with QSCC.
    wait_for_blocks(out, start["height"], samples)
    after = cpu()
    samples.append(dict(t=lab.millis(), **after))
    origin = int((out / "origin").read_text())
    for sample in samples:
        sample["t"] -= origin
    run.save(out / "cpu.json", samples)
    run.save(out / "quota.json", dict(cpu_max="15000 100000", cpuset="2",
             **{k: after[k] - before[k] for k in before}))
    run.collect(out, start["height"], wall)
    row = measure(out, seconds, rate)
    print("measured", name, rate, {k:row[k] for k in
          ("actual","total","all_delay","coverage","committed","unresolved","drain_s")})
    if row["unresolved"]:
        raise RuntimeError("Unresolved IDs: check the ledger tail before starting another round")
    if not row["input_ok"]:
        print("EXCLUDE: invalid input rate", out.name)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("label")
    p.add_argument("--resume", action="store_true", help="recheck the tail and append new trial directories")
    p.add_argument("rounds", nargs="+", help="fixed:300:60 or v002:200:30")
    args = p.parse_args()
    if not re.fullmatch("[a-zA-Z0-9_-]+", args.label):
        p.error("bad batch name")
    out = lab.ROOT / "runs" / args.label
    out.mkdir(parents=True, exist_ok=args.resume)
    completed = sorted(out.glob("[0-9][0-9]-*"))
    if args.resume and (not completed or lab.owner().get("folder") != str(out.resolve())):
        raise ValueError("No matching native batch")
    with lab.exclusive(), patch.object(native, "start", start_limited), native.network(out, None, False):
        print("Cgroup ready", cpu())
        if args.resume:
            src = completed[-1]
            old = json.loads((src / "metrics.json").read_text())
            audit_dir = out / ("tail-" + src.name)
            audit_dir.mkdir()
            for pattern in ("start*.txt", "tx-*.jsonl", "clock.json", "events.json", "start.json",
                            "origin", "decisions.json", "cpu.json", "quota.json"):
                for f in src.glob(pattern):
                    shutil.copyfile(f, audit_dir / f.name)
            start = json.loads((src / "start.json").read_text())
            run.collect(audit_dir, int(start["height"]), 0)
            result = measure(audit_dir, old["send_s"], old["target"])
            print("Tail recheck", result["committed"], "unresolved", result["unresolved"])
            if result["unresolved"]:
                raise RuntimeError("Tail still incomplete")
        for idx, spec in enumerate(args.rounds, 1 + len(completed)):
            mode, rate, seconds = spec.split(":")
            name = mode if mode == "fixed" else "strategy_2." + mode
            if idx > 1:
                time.sleep(5)
            experiment(out / f"{idx:02}-{mode}-{rate}", name, int(rate), int(seconds))


def wait_for_blocks(out, first, samples):
    from metrics import PRE_ORDER_ERRORS
    expected = 0
    for trace in out.glob("tx-*.jsonl"):
        with trace.open() as stream:
            for line in stream:
                item = json.loads(line)
                if len(item) == 4:
                    expected += 1
                elif item[2] == "ERROR" and any(s in item[3] for s in PRE_ORDER_ERRORS):
                    expected -= 1
    configs = {e["block"] for e in json.loads((out / "events.json").read_text())}
    last, previous = time.monotonic(), 0
    limited = any(b'"TIMEOUT"' in f.read_bytes() for f in out.glob("tx-*.jsonl"))
    while True:
        guard()
        with (lab.LAB / "org1.log").open("rb") as f:
            committed = sum(int(n) for h, n in re.findall(
                rb"\[mychannel\] Committed block \[(\d+)\] with (\d+)", f.read())
                if int(h) >= first and int(h) not in configs)
        if committed > previous:
            last, previous = time.monotonic(), committed
        # Physical slots may include repeated broadcasts. Let the 4 s timer
        # expire, check both peers against the Orderer, then validate unique IDs.
        if committed >= expected and (not limited or time.monotonic() - last > 6):
            height = lab.status()["height"]
            logs = (lab.LAB / "org1-commits.jsonl").read_text().splitlines()
            if int(height) == json.loads(logs[-1])[0] + 1:
                return
        if time.monotonic() - last > 120:
            raise TimeoutError("Missing business commits and no ledger progress")
        samples.append(dict(t=lab.millis(), **cpu()))
        time.sleep(1)


def do_load(out, name, rate, seconds, policy, first, samples):
    events, observations = [], []
    change = None
    current = 10
    next_tick = None
    configs = set()
    started = time.monotonic()
    with ThreadPoolExecutor(1) as pool, launch(out, rate, seconds) as (proc, stream):
        while proc.poll() is None:
            time.sleep(.025)
            if lab.millis() - samples[-1]["t"] >= 1000:
                guard()
                samples.append(dict(t=lab.millis(), **cpu()))
            if time.monotonic() - started > seconds + 360:
                raise TimeoutError("Caliper did not finish")
            if change and change.done():
                event = change.result()
                events.append(event)
                configs.add(event["block"])
                current = event["count"]
                change = None
            origin = stream.origin()
            if origin is None:
                continue
            tick = lab.millis()
            if next_tick is None:
                next_tick = origin + 2000
            if tick < next_tick:
                continue
            next_tick = tick + 1000
            if tick >= origin + seconds*1000 or change:
                continue
            sent, latency, pending = stream.sample(tick)
            throughput = peer_rate(first, tick, configs)
            choice = decide(policy, sent, throughput, latency, pending, current)
            if choice is None:
                raise ValueError("No usable policy output")
            observations.append(dict(ms=tick-origin, sent=sent, throughput=throughput,
                                     latency=latency, pending=pending, current=current, choice=choice))
            if choice != current:
                print("decision", observations[-1])
                change = pool.submit(apply_capacity, dict(count=choice, timeout="4s",
                                                            online=True, decision=tick))
        if change:
            events.append(change.result())
        if proc.returncode:
            raise RuntimeError(f"See {out}/caliper.log")
        origin = stream.finish()
    run.save(out / "events.json", events)
    run.save(out / "decisions.json", observations)


def peer_rate(first, tick, configs):
    # Org1 log has block sizes. The paired monotonic timestamps determine window membership.
    with (lab.LAB / "org1-commits.jsonl").open() as f:
        active = {h for h, t in (json.loads(line) for line in f if line.endswith("\n"))
                  if h >= first and h not in configs and tick - 2000 <= t < tick}
    if not active:
        return 0.
    with (lab.LAB / "org1.log").open("rb") as f:
        f.seek(max(0, os.fstat(f.fileno()).st_size - 2048 * 1024))
        pairs = re.findall(rb"\[mychannel\] Committed block \[(\d+)\] with (\d+)", f.read())
    counts = {int(h): int(n) for h, n in pairs}
    if active - counts.keys():
        raise RuntimeError("Partial block observations")
    return sum(counts[h] for h in active) / 2


if __name__ == "__main__":
    main()
