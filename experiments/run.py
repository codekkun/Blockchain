"""Reproducible fixed-rate Caliper campaigns. Run from any working directory."""
import concurrent.futures
import argparse
from contextlib import contextmanager
import csv
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import platform
import random
import re
import shutil
import subprocess
import signal
import time
import urllib.request
from threading import Event

import lab
import feedback
from audit import audit, read, records, require
from lab import COMPOSE, HERE, LAB, MODULES, PEER, ROOT, batch, exclusive, node_env, output, status

RUNS = Path(os.environ.get("FEDCHAIN_RUNS", ROOT / "runs")).resolve()
WORKERS = 10


def now():
    return lab.millis()


@contextmanager
def keep_awake():
    # Keep Windows from idling into standby mid-trial. No display or power-plan changes.
    if os.name != "nt":
        yield
        return
    import ctypes
    set_state = ctypes.windll.kernel32.SetThreadExecutionState
    set_state.argtypes = [ctypes.c_uint]
    set_state.restype = ctypes.c_uint
    previous = set_state(0x80000000 | 0x00000001)  # ES_CONTINUOUS | ES_SYSTEM_REQUIRED
    if not previous:
        raise OSError("Unable to keep Windows awake for the campaign")
    try:
        yield
    finally:
        set_state(previous)


def save(path, obj):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(obj, indent=2, ensure_ascii=False), encoding="utf8")
    temp.replace(path)


def spec(trial):
    stages = trial["stages"]
    if not stages or any(s <= 0 or rate <= 0 or (s * rate) % WORKERS for s, rate in stages):
        raise ValueError("Every stage needs equal, positive integer worker quotas")
    if trial["mode"] == "W4" and sum(s*r for s, r in stages) > 4095*WORKERS:
        raise ValueError("W4 requires at most 4095 distinct keys per worker")
    opts = {"stages": stages, "stagger": trial.get("stagger", False)}
    return {"test": {"name": "FedChain", "description": "Paired uploads",
                     "workers": {"type": "local", "number": WORKERS},
                     "rounds": [{"label": "upload", "txNumber": sum(s*r for s, r in stages),
                                 "rateControl": {"type": "pace.js", "opts": opts},
                                 "workload": {"module": "workload.js", "arguments": {
                                     "mode": trial["mode"], "seed": trial["seed"]}}}]}}


def submit_config(event):
    event["command"] = now()
    event["block"] = batch(event["count"], event["timeout"])
    if event.get("online"):
        # Wait for the local committing peer, without requiring every peer to catch the orderer.
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        deadline = time.monotonic()+120
        while True:
            with opener.open("http://127.0.0.1:19441/metrics", timeout=5) as response:
                match = re.search(r'^ledger_blockchain_height\{channel="mychannel"\} (\S+)',
                                  response.read().decode(), re.MULTILINE)
            if match and int(float(match[1])) > event["block"]:
                break
            if time.monotonic() > deadline:
                raise TimeoutError("Org1 did not commit the configuration")
            time.sleep(.1)
    event["returned"] = now()
    return event


def monitor(out, done, sampler=None):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    metrics = ("process_cpu_seconds_total", "process_resident_memory_bytes",
               'blockcutter_block_fill_duration_sum{channel="mychannel"}',
               'blockcutter_block_fill_duration_count{channel="mychannel"}',
               'ledger_blockchain_height{channel="mychannel"}')
    with (out / "resources.jsonl").open("w") as dest:
        while not done.is_set():
            sample = {"time": now(), "free": shutil.disk_usage(out).free}
            sample["workspaceFree"] = shutil.disk_usage(ROOT).free
            if sampler:
                sample["cpu015"] = sampler()
            for i, name in enumerate(("orderer", "peer1", "peer2")):
                with opener.open(f"http://127.0.0.1:1944{i}/metrics", timeout=6 if sampler else 3) as response:
                    lines = response.read().decode().splitlines()
                sample[name] = {k.split("{")[0]: float(v) for k, _, v in
                                (line.partition(" ") for line in lines) if k in metrics}
            print(json.dumps(sample), file=dest, flush=True)
            done.wait(2)


@contextmanager
def manager(cmd, out, log):
    # A failed configuration change must not leave workers sending into the next trial.
    proc = subprocess.Popen(cmd, cwd=HERE, env=node_env(FC_DIR=str(out)), stdout=log,
                            stderr=subprocess.STDOUT, start_new_session=os.name != "nt")
    try:
        yield proc
    finally:
        if proc.poll() is None:
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], check=False)
            else:
                os.killpg(proc.pid, signal.SIGTERM)
            proc.wait(timeout=15)


def pressure(out, trial, guard=None, observer=None):
    config = spec(trial)
    if trial.get("study") == "cpu015-02" and trial.get("recordInput"):
        config["test"]["rounds"][0]["workload"]["arguments"]["recordInput"] = True
    save(out / "test.json", config)
    cmd = ["node", str(MODULES / "@hyperledger/caliper-cli/caliper.js"), "launch", "manager",
           "--caliper-workspace", ".", "--caliper-networkconfig", str(LAB / "network.json"),
           "--caliper-benchconfig", str(out / "test.json"), "--caliper-flow-only-test",
           "--caliper-fabric-gateway-enabled", "--caliper-report-path", str(out / "caliper.html")]
    switches = list(trial.get("switches", []))
    events = []
    save(out / "events.json", events)
    origin = None
    pending = None
    live = None
    duration = sum(sec for sec, _ in trial["stages"])
    deadline = now() + (duration + 180)*1000
    with (out / "caliper.log").open("wb") as log, concurrent.futures.ThreadPoolExecutor(1) as pool, \
            manager(cmd, out, log) as proc:
        while proc.poll() is None:
            if guard is not None and guard.done():
                guard.result()
            if now() > deadline:
                raise TimeoutError(f"Caliper stalled in {out}")
            if origin is None and len(list(out.glob("ready-*"))) == WORKERS:
                origin = now() + 1000
                save(out / "origin", origin)
                if trial.get("policy") in feedback.ALL_ONLINE:
                    live = feedback.Live(out, trial["policy"], origin)
                elif observer:
                    live = observer
                    live.start(origin)
            if pending is not None and pending.done():
                events.append(pending.result())
                save(out / "events.json", events)
                if live:
                    live.control.current = events[-1]["count"]
                pending = None
            tick = now()
            if live and (observer or tick < origin + duration*1000):
                count = live.poll(tick, pending is not None)
                if count is not None:
                    timeout = feedback.online_timeout(trial["policy"], count)
                    pending = pool.submit(submit_config, dict(count=count, timeout=timeout,
                                                              online=True, decision=tick))
            if origin and switches and not pending and now() - origin >= switches[0][0]*1000:
                _, count, timeout = switches.pop(0)
                pending = pool.submit(submit_config, dict(count=count, timeout=timeout, decision=now()))
            time.sleep(.05)
        if pending is not None:
            events.append(pending.result())
            save(out / "events.json", events)
        if proc.returncode or not origin or switches or not (out / "caliper.html").exists():
            raise RuntimeError(f"Caliper failed; inspect {out / 'caliper.log'}")


def collect(out, first, wall):
    end = status()
    save(out / "end.json", end)
    since = str(wall // 1000 - 2)
    if lab.NATIVE_CONFIG:
        from native import commit_log
        commit_log(out / "peer.log", first, end["height"])
    else:
        docker_log(out, since)
    with (out / "blocks.jsonl").open("wb") as dest:
        opts = ["--size"] if read(out / "trial.json").get("study") in ("local-rate-02", "local-rate-03", "cpu015-01", "cpu015-02") else []
        subprocess.run(["node", str(HERE / "blocks.js"), str(first), str(end["height"]), *opts],
                       check=True, env=node_env(), stdout=dest, timeout=240)


def docker_log(out, since):
    with (out / "peer.log").open("wb") as dest:
        with subprocess.Popen(COMPOSE + ["logs", "--no-color", "--no-log-prefix", "--since", since, PEER],
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as proc:
            for line in proc.stdout:
                if b"Committed block" in line and b"mychannel" in line:
                    dest.write(line)
        if proc.returncode:
            raise RuntimeError("Cannot read Peer commit times")


def check_space(folder, trials):
    # The three short, standalone smoke tests send at most 1,800 requests.
    smoke_only = all("rep" not in t and not t.get("preload") and
                     sum(s*r for s, r in t["stages"]) <= 1800 for t in trials)
    minimum = 1 if smoke_only else 2
    if min(shutil.disk_usage(ROOT).free, shutil.disk_usage(folder).free) < minimum * 1024**3:
        raise RuntimeError(f"Need at least {minimum} GiB free on workspace and results volumes")


def run(out, trial):
    check_space(out.parent, [trial])
    out.mkdir(parents=True)
    save(out / "trial.json", trial)
    if lab.NATIVE_CONFIG:
        save(out / "clock.json", dict(source="org1-log-receipt", offsetMs=lab.OFFSET_MS))
    status()
    config = batch(trial["count"], trial["timeout"])
    start = status(config + 1)
    save(out / "start.json", start)
    sampler = None
    if trial.get("study") in ("cpu015-01", "cpu015-02"):
        from cpu015 import Sampler
        sampler = Sampler(out)
    wall = now()
    print(out.name, "start", start["height"], flush=True)
    done = Event()
    with concurrent.futures.ThreadPoolExecutor(1) as pool:
        resources = pool.submit(monitor, out, done, sampler)
        try:
            if trial.get("study") == "cpu015-02" and trial.get("live"):
                from policy_observer import feed
                with feed(out, start["height"]) as observer:
                    pressure(out, trial, resources, observer)
                    sampler.finish(start["height"], wall)
            else:
                pressure(out, trial, resources if sampler else None)
                if sampler:
                    sampler.finish(start["height"], wall)
        finally:
            done.set()
        resources.result()
    collect(out, start["height"], wall)
    if trial.get("study") in ("local-rate-01", "local-rate-02", "local-rate-03", "cpu015-01", "cpu015-02"):
        from local_rate import collect_cuts
        collect_cuts(out, trial)
    result = audit(out)
    print(out.name, "audited", result["valid"], "/", result["n"],
          "validTPS", round(result["validTPS"], 2), "p95", result["p95Ms"], flush=True)
    save(out / "result.json", result)
    return result


def smoke(kind):
    stage = {"fixed": [8, 50], "switch": [18, 100], "hot": [8, 100]}[kind]
    return dict(mode="W1" if kind == "hot" else "W3", seed=42, count=10, timeout="4s", warmup=2,
                stages=[stage], switches=[[4, 50, "200ms"], [11, 10, "4s"]] if kind == "switch" else [])


def preload(seed):
    # UpdateLocalModel can materialize new keys without expanding the quadratic
    # similarity matrix. These writes are verified outside the measurement runs.
    return [dict(preload=True, mode=mode, seed=seed+i, count=count, timeout="4s",
                 stages=[stage], warmup=0)
            for i, (mode, count, stage) in enumerate([("W3", 10, [2, 50]), ("W4", 50, [125, 150])])]


def saturation_plan(seed, rates, reps, counts):
    """Counterbalance capacities and input order while sharing a seed within each pair."""
    rng = random.Random(seed)
    rates, counts = list(rates), list(counts)
    if not rates or len(set(rates)) != len(rates) or reps < 1 or not counts or len(set(counts)) != len(counts):
        raise ValueError("Expected unique rates and capacities, and positive repetitions")
    if not set(counts) <= {10, 50} or any(r <= 0 or r > 250 for r in rates):
        raise ValueError("Select capacity 10 or 50 and a rate within the preloaded W4 pool (1-250)")
    rng.shuffle(rates)
    rng.shuffle(counts)
    positions = {r: i for i, r in enumerate(rates)}
    plan = []
    for rep in range(reps):
        for rate in rates:
            paired = rng.randrange(2**31)
            # Extend only warmup to reach an equal integer quota per worker.
            sec = next(s for s in range(75, 75+WORKERS) if (s*rate) % WORKERS == 0)
            if sec * rate > 18750:
                raise ValueError("Not enough preloaded W4 keys")
            for count in (counts if (rep+positions[rate]) % 2 == 0 else counts[::-1]):
                plan.append(dict(mode="W4", rep=rep+1, count=count, timeout="4s", seed=paired,
                                 stages=[[sec, rate]], warmup=sec-60, checkVersions=True, saturation=True))
        if len(rates) > 1:
            rates = rates[1:] + rates[:1]
    return plan


def schedule(kind, seed, rates=None, reps=None, counts=None):
    if kind == "saturation":
        return saturation_plan(seed, rates or [150, 200], 3 if reps is None else reps, counts or [10, 50])
    if any(value is not None for value in (rates, reps, counts)):
        raise ValueError("--rates, --reps and --counts apply only to saturation")
    rng = random.Random(seed)
    if kind in ("fixed", "switch", "hot"):
        return [dict(smoke(kind), seed=seed)]
    if kind == "w4":
        arms = [(mode, count) for mode in ("W3", "W4") for count in (10, 50)]
        rng.shuffle(arms)
        plan = []
        for rep in range(3):
            paired_seed = rng.randrange(2**31)
            # Three distinct positions per arm and no repeated directed neighbors within blocks.
            for offset in (0, 1, 3, 2):
                mode, count = arms[(offset+rep) % 4]
                plan.append(dict(rep=rep+1, mode=mode, count=count, timeout="4s", seed=paired_seed,
                                 stages=[[75, 250]], warmup=15, checkVersions=True))
        return plan
    if kind == "p0":
        groups = [(mode, count, "4s") for mode in ("W1", "W2", "W3") for count in (10, 50)]
        rates = [100, 250]
    elif kind == "screen":
        groups = [("W3", count, "4s") for count in (10, 30, 50)]
        groups += [("W3", 50, timeout) for timeout in ("100ms", "200ms", "500ms")]
        rates = [50, 150, 250, 400]
    else:
        raise ValueError(kind)
    plan = []
    for rep in range(1, 4):
        rng.shuffle(rates)
        for rate in rates:
            paired_seed = rng.randrange(2**31)
            rng.shuffle(groups)
            for mode, count, timeout in groups:
                plan.append(dict(rep=rep, mode=mode, seed=paired_seed, count=count, timeout=timeout,
                                 stages=[[75, rate]], warmup=15))
    return plan


def manifest():
    files = [p for p in HERE.iterdir() if p.suffix in (".py", ".js", ".sh", ".yaml")]
    files.extend(p for p in (ROOT / "algorithms/strategy_1/v001").glob("*") if p.suffix in (".py", ".json"))
    files.extend(p for p in (HERE / "localrate").iterdir() if p.suffix in (".go", ".patch", ".py", ".sh"))
    files.append(ROOT / ".deps/caliper/package-lock.json")
    files.extend((ROOT / "fabric22/fabric-samples/chaincode/fedchain/go").glob("*.go"))
    files.append(ROOT / "fabric22/fabric-samples/blockchain-network/configtx/configtx.yaml")
    net = ROOT / "fabric22/fabric-samples/blockchain-network/builder"
    files.extend(net / name for name in ("runner.go", "bin/build", "bin/detect", "core.yaml"))
    files.extend(ROOT / "fabric22/fabric-samples/chaincode/fedchain/go" / ext
                 for ext in ("go.mod", "go.sum"))
    digests = {p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    # Use the same logical keys in published manifests regardless of the backend.
    for path in ("builder/fedchain", "builder/bin/run"):
        digests[".lab/" + path] = hashlib.sha256((LAB / path).read_bytes()).hexdigest()
    if lab.NATIVE_CONFIG:
        from native import versions
        platform_info = versions()
    else:
        platform_info = dict(backend="compose", fabric=output(*COMPOSE, "exec", "-T", "tools", "peer", "version"),
                             docker=output("docker", "info", "--format", "{{.ServerVersion}} {{.NCPU}} {{.MemTotal}}").strip(),
                             images=output(*COMPOSE, "images", "--format", "json"))
    git = ("git", "-C", str(ROOT))
    return dict(created=dt.datetime.now(dt.timezone.utc).isoformat(),
                git=output(*git, "rev-parse", "HEAD").strip(),
                dirty=bool(output(*git, "status", "--porcelain", "--untracked-files=normal").strip()),
                host=platform.platform(), cpus=os.cpu_count(), python=platform.python_version(),
                node=output("node", "--version").strip(), sha256=digests, **platform_info)


def trial_dir(folder, i, trial):
    if "policy" in trial:
        return folder / f"{i:02d}-{trial['scenario']}-{trial['policy']}"
    return folder / f"{i:02d}-{trial['mode']}-{trial['count']}-{trial['stages'][0][1]}"


def archive_incomplete(out):
    if out.is_symlink() or out.resolve().parent != out.parent.resolve():
        raise ValueError(f"Unsafe trial directory: {out}")
    backup = out.with_name(f"interrupted-{out.name}-{now()}")
    out.rename(backup)
    print("Previous attempt preserved at", backup, flush=True)


def write_csv(path, rows):
    temp = path.with_suffix(".tmp")
    with temp.open("w", newline="", encoding="utf8") as dest:
        writer = csv.DictWriter(dest, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)
    temp.replace(path)


def carry_versions(previous, plan):
    """Link a follow-up W4 sweep to the preceding batch, including the reset configuration."""
    source = previous / "initial-versions.json"
    latest = read(source) if source.exists() else {}
    stages = read(previous / "plan.json")
    for i, trial in enumerate(stages, 1):
        out = trial_dir(previous, i, trial)
        require((out/"result.json").exists() and read(out/"trial.json") == trial, "Incomplete previous batch")
        if trial["mode"] == "W4":
            for tx in records(out / "blocks.jsonl"):
                if tx["code"] == 0:
                    latest[tx["org"]] = [tx["height"], tx["index"]]
    previous_end = read(trial_dir(previous, len(stages), stages[-1])/"end.json")
    actual = status()
    require(actual == previous_end or
            (actual["height"] == previous_end["height"]+1 and
             actual["previousBlockHash"] == previous_end["currentBlockHash"]),
            "Unexpected ledger gap after previous batch")
    quota = max(s*r//WORKERS for t in plan for s, r in t["stages"])
    required = {"w"+(str(i) if i else "")+f"{j:03x}" for i in range(WORKERS) for j in range(1, quota+1)}
    require(required <= latest.keys(), "Previous batch does not cover all requested W4 keys")
    return latest


def campaign(kind, label, seed, retry=False, rates=None, reps=None, counts=None, previous=None, keep=False):
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", label):
        raise ValueError("Use a simple campaign name")
    folder = RUNS / label
    plan = schedule(kind, seed, rates, reps, counts)
    if previous and kind != "saturation":
        raise ValueError("--previous applies only to saturation")
    if folder.resolve().parent != RUNS.resolve():
        raise ValueError("Campaign outside runs directory")
    setup = []
    if kind == "w4":
        setup = preload(seed)
    elif kind == "saturation" and not previous:
        setup = preload(seed)[1:]
    execute_batch(folder, plan, setup, retry, previous, keep)


def execute_batch(folder, plan, setup, retry=False, previous=None, keep=False, reference=None, *,
                  before_cleanup=None):
    """One network per batch, including preloads. Offline reports never manage Docker."""
    from report import report

    folder = folder.resolve()
    if any(folder.is_relative_to(p.resolve()) for p in (LAB, ROOT / ".lab", ROOT / ".native-lab")):
        raise ValueError("Results must be outside the disposable .lab directory")
    folder.mkdir(parents=True, exist_ok=True)
    if (folder / "plan.json").exists():
        if read(folder / "plan.json") != plan:
            raise ValueError("Schedule changed; use a new campaign name")
        if lab.owner().get("folder") != str(folder) and all(
                (trial_dir(folder, i, t) / "result.json").is_file() for i, t in enumerate(plan, 1)):
            report(folder, False)
            return
    elif any(folder.iterdir()):
        raise ValueError("Campaign folder is not empty; use a new label")
    check_space(folder, setup + plan)
    with lab.batch_network(folder, previous, keep):
        measure(folder, plan, setup, retry, previous, reference)
        report(folder, False)
        if before_cleanup:
            before_cleanup()


def measure(folder, plan, setup, retry, previous, reference):
    current = manifest()
    if plan[0].get("study"):
        require(current.get("dirty") is False, "Commit or set aside source edits before a study batch")
    shared = ("experiments/pace.js", "experiments/workload.js", ".deps/caliper/package-lock.json",
              ".lab/builder/fedchain", ".lab/builder/bin/run")
    if "policy" in plan[0]:
        shared += ("experiments/feedback.py", "experiments/dynamic.py", "experiments/run.py",
                   "experiments/clock.js", "experiments/network.sh", "experiments/native.py")
        if plan[0].get("study"):
            shared += ("experiments/study.py",)
    if reference:
        original = read(reference / "manifest.json")
        for key in shared:
            require(current["sha256"][key] == original["sha256"][key], f"{key} changed since reference")
    if (folder / "plan.json").exists():
        original = read(folder / "manifest.json")
        require(current.get("backend") == original.get("backend"), "Different deployment backend")
        if plan[0].get("study"):
            require(current["git"] == original["git"], "Use the original study commit to resume")
        for key in shared:
            if current["sha256"][key] != original["sha256"][key]:
                raise ValueError(f"{key} changed; use a new campaign name")
        if current["sha256"] != original["sha256"]:
            save(folder / f"resume-{now()}.json", current)
    else:
        if previous:
            save(folder / "initial-versions.json", carry_versions(previous, plan))
        save(folder / "manifest.json", current)
        (folder / "source").mkdir()
        for path in HERE.iterdir():
            if path.suffix in (".py", ".js", ".sh", ".yaml"):
                shutil.copy2(path, folder / "source")
        save(folder / "plan.json", plan)
    rows = []
    changed = False
    jobs = [(trial_dir(folder, i, t), t) for i, t in enumerate(plan, 1)]
    jobs = [(folder / ("preload-" + t["mode"]), t) for t in setup] + jobs
    try:
        for out, trial in jobs:
            if (out / "trial.json").exists() and read(out / "trial.json") != trial:
                raise ValueError(f"Trial mismatch at {out}")
            if (out / "result.json").exists():
                data = audit(out)
            else:
                if out.exists():
                    if not retry:
                        if trial.get("study"):
                            raise ValueError(f"Interrupted study at {out}. Inspect logs and restart the whole "
                                             "paired batch as documented in experiments/RESERVE.md.")
                        raise ValueError(f"Inspect {out} first; use --retry-incomplete to archive and repeat")
                    archive_incomplete(out)
                changed = True
                data = run(out, trial)
            if trial.get("preload"):
                if plan[0].get("saturation") and trial["mode"] == "W4":
                    versions = {t["org"]: [t["height"], t["index"]]
                                for t in records(out / "blocks.jsonl") if t["code"] == 0}
                    require(len(versions) == data["n"], "Invalid saturation preload")
                    save(folder / "initial-versions.json", versions)
                continue
            rows.append(dict(rep=trial.get("rep", 0), rate=trial["stages"][0][1], **data))
            write_csv(folder / "summary.csv", rows)
    finally:
        if changed:
            status(batch(10, "4s") + 1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("kind", choices=["fixed", "switch", "hot", "p0", "w4", "screen", "saturation"])
    parser.add_argument("label")
    parser.add_argument("--seed", type=int, default=20261217)
    parser.add_argument("--retry-incomplete", action="store_true")
    parser.add_argument("--rates", type=int, nargs="+")
    parser.add_argument("--reps", type=int)
    parser.add_argument("--counts", type=int, nargs="+")
    parser.add_argument("--previous", type=Path, help="preceding W4 batch directory for exact version replay")
    parser.add_argument("--keep-ledger", action="store_true", help="retain this network for an explicit follow-up")
    args = parser.parse_args()
    with exclusive(), keep_awake():
        campaign(args.kind, args.label, args.seed, args.retry_incomplete, args.rates, args.reps, args.counts,
                 args.previous, args.keep_ledger)
