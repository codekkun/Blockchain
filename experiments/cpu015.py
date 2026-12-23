"""W1 sweep with KUN's cpu_015 Orderer limit. Run on a dedicated Compose network."""

import argparse
import csv
import itertools
import json
import os
import re
import shutil
import statistics
import time
from collections import Counter
from contextlib import contextmanager

import lab
import local_v2
import local_v21
import run
from audit import errors, read, records, require
from local_rate import ORDERER
from versions import boundaries

STUDY = "cpu015-01"
DEST = lab.ROOT / "docs/results" / STUDY
LOCAL = "Rate-V3-50"
ARMS = ("Fixed-10", LOCAL, "Fixed-50")
PROFILE = {"CpusetCpus": "2", "CpuPeriod": 100000, "CpuQuota": 15000, "NanoCpus": 0, "Memory": 0}
RATES = range(50, 301, 50)


def batches():
    for policy in ARMS:
        adaptive = policy == LOCAL
        group = []
        for i, rate in enumerate([50, *RATES]):
            group.append(
                {
                    "study": STUDY,
                    "mode": "W1",
                    "policy": policy,
                    "scenario": f"T{rate:03}" if i else "preheat",
                    "rep": 1,
                    "seed": 150000 + i,
                    "stages": [[40 if i else 10, rate]],
                    "warmup": 0,
                    "checkVersions": True,
                    "count": 10 if policy == "Fixed-10" else 50,
                    "timeout": "4s",
                    "cutter": "rate3" if adaptive else "official",
                    "parameters": local_v21.configuration(local_v21.LONG)[-1] if adaptive else {},
                }
            )
        yield group


@contextmanager
def deployment(t):
    commands = lab.COMPOSE[:], lab.TOOLS[:]
    opts = ["-f", str(lab.HERE / "compose.cpu015.yaml")]
    try:
        lab.TOOLS[len(lab.COMPOSE) : len(lab.COMPOSE)] = opts
        lab.COMPOSE.extend(opts)
        with local_v2.settings(t):
            yield
    finally:
        lab.COMPOSE[:], lab.TOOLS[:] = commands


def memory():
    if os.name == "nt":
        import ctypes

        buf = (ctypes.c_ulonglong * 8)()
        buf[0] = 64
        require(ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(buf)), "Free RAM unavailable")
        return buf[2]
    with open("/proc/meminfo") as f:
        return int(re.search(r"MemAvailable:\s+(\d+)", f.read())[1]) * 1024


def disk(out):
    paths = [out, lab.ROOT]
    if os.name == "nt":
        paths.append(os.environ["SystemDrive"] + "/")
    free = min(shutil.disk_usage(p).free for p in paths)
    require(free > 10 * 2**30, "Less than 10 GiB free")
    return free


class Sampler:
    def __init__(self, out):
        self.out = out
        self.low = 0
        self.container = lab.output(*lab.COMPOSE, "ps", "-q", ORDERER).strip()
        cfg = json.loads(
            lab.output("docker", "inspect", "--format", "{{json .HostConfig}}", self.container)
        )
        actual = {k: cfg[k] for k in PROFILE}
        require(actual == PROFILE, f"Wrong Orderer limits {actual}")
        run.save(out / "profile.json", actual)
        self()

    def __call__(self):
        ram = memory()
        self.low = self.low + 1 if ram < 250 * 2**20 else 0
        require(self.low < 5, "Available memory below 250 MiB")
        free = disk(self.out)
        base = "/sys/fs/cgroup/"
        before = run.now()
        lines = lab.output(
            "docker",
            "exec",
            self.container,
            "cat",
            base + "cpu.max",
            base + "cpuset.cpus.effective",
            base + "cpu.stat",
            timeout=8,
        ).splitlines()
        after = run.now()
        require(lines[:2] == ["15000 100000", "2"], "Effective CPU settings changed")
        return dict(
            time=(before + after) // 2,
            ram=ram,
            free=free,
            probeMs=after - before,
            **{k: int(v) for k, v in (line.split() for line in lines[2:])},
        )

    def finish(self, first, wall):
        # A client-side timeout does not imply a failed commit. Keep collecting
        # until every orderable request is accounted for in Org1's ledger.
        with (self.out / "caliper.log").open(encoding="utf8", errors="replace") as f:
            timed, rejected, _ = errors(f)
        if timed:
            n = (
                sum(1 for p in self.out.glob("client-*.jsonl") for _ in records(p))
                - len(rejected)
                + len(read(self.out / "events.json"))
            )
            deadline = time.monotonic() + 120
            while True:
                run.docker_log(self.out, str(wall // 1000 - 2))
                log = (self.out / "peer.log").read_text()
                count = sum(
                    int(size)
                    for h, size in re.findall(r"\[mychannel\] Committed block \[(\d+)\] with (\d+)", log)
                    if int(h) >= first
                )
                if count >= n:
                    break
                require(time.monotonic() < deadline, "Timed out waiting for ledger drain")
                time.sleep(2)
        run.save(self.out / "final-cpu.json", self())


def read_tx(out):
    with (out / "caliper.log").open(encoding="utf8", errors="replace") as f:
        mvcc = {
            m[1]
            for line in f
            if (
                m := re.search(
                    r"TransactionError: Commit of transaction ([0-9a-f]{64}) failed on peer .* with status MVCC_READ_CONFLICT",
                    line,
                )
            )
        }
    with (out / "joined.csv").open(encoding="utf8") as f:
        for tx in csv.DictReader(f):
            timeout = tx["timeout"] == "True"
            conflict = tx["txid"] in mvcc
            require(not conflict or tx["code"] == "11", "Conflict receipt does not match ledger")
            confirmed = (tx["status"] == "success" or conflict) and not timeout
            yield {
                "worker": int(tx["worker"]),
                "seq": int(tx["seq"]),
                "sent": int(tx["sent"]),
                "final": int(tx["final"]),
                "commit": int(tx["commit"] or -1),
                "code": int(tx["code"] or -1),
                "height": int(tx["height"] or -1),
                "confirmed": int(confirmed),
                "timeout": int(timeout),
            }


def samples(out):
    require(read(out / "profile.json") == PROFILE, "Unexpected CPU profile")
    data = [r["cpu015"] for r in records(out / "resources.jsonl")]
    data.append(read(out / "final-cpu.json"))
    return sorted(data, key=lambda s: s["time"])


def classify(actual, target, ratio, growth, backlog, missing):
    if missing or actual <= 0 or abs(actual - target) > target * 0.05:
        return "INVALID"
    if ratio >= 0.95:
        return "UNCERTAIN" if backlog else "TRACKING"
    if backlog or (growth is not None and growth >= 0.2):
        return "OVERLOAD_CANDIDATE"
    return "UNCERTAIN"


def metrics(t, tx, cpu, previous):
    seconds = sum(s for s, _ in t["stages"])
    count = sum(s * r for s, r in t["stages"])
    target = t["stages"][0][1] if len(t["stages"]) == 1 else count / seconds
    require(len(tx) == count, "Wrong request count")
    start = min(r["sent"] for r in tx)
    stop = start + 1000 * seconds
    last = max(r["commit"] for r in tx)
    require(
        cpu[0]["time"] <= start < last <= cpu[-1]["time"] and stop <= cpu[-1]["time"],
        "Incomplete CPU window",
    )
    require(all(0 <= b["time"] - a["time"] < 15000 for a, b in itertools.pairwise(cpu)), "CPU sampling gap")
    meta = {"policy": t["policy"], "scenario": t["scenario"], "target": target}
    receipts = [r for r in tx if r["confirmed"]]

    def delay(rows):
        lag = [r["final"] - r["sent"] for r in rows]
        return statistics.mean(lag) / 1000 if lag else None

    def usage(lo, hi):
        a, b = [min(cpu, key=lambda s: abs(s["time"] - stamp)) for stamp in (lo, hi)]

        def diff(k):
            return b[k] - a[k]

        require(diff("time") > 0 and diff("nr_periods") > 0, "Short CPU interval")
        return {
            "cores": diff("usage_usec") / diff("time") / 1000,
            "periods": diff("nr_periods"),
            "throttled": diff("nr_throttled"),
            "throttle_s": diff("throttled_usec") / 1e6,
            "sample_ms": diff("time"),
        }

    windows = []
    for i in range(0, seconds, 10):
        lo = start + 1000 * i
        hi = lo + 10000
        rows = [r for r in receipts if lo <= r["final"] < hi]
        windows.append(
            dict(
                **meta,
                from_s=i,
                sent=sum(lo <= r["sent"] < hi for r in tx),
                committed=sum(lo <= r["commit"] < hi for r in tx),
                confirmed=len(rows),
                delay_s=delay(rows),
                pending=sum(r["sent"] < hi <= r["final"] for r in tx),
                **usage(lo, hi),
            )
        )
    p = [w["pending"] for w in windows[1:]]
    backlog = any(a < b < c <= p[-1] for a, b, c in zip(p, p[1:], p[2:]))
    steady = delay(r for r in receipts if start + 10000 <= r["final"] < stop)
    growth = steady / previous - 1 if previous and steady is not None else None
    actual = sum(r["sent"] < stop for r in tx) / seconds
    counts = Counter(r["code"] for r in tx)
    committed = len(tx) - counts[-1]
    elapsed = (last - start) / 1000
    total = committed / elapsed
    ratio = total / actual
    peak = current = 0
    for _, d in sorted([(r["sent"], 1) for r in tx] + [(r["final"], -1) for r in tx]):
        current += d
        peak = max(current, peak)
    label = classify(actual, target, ratio, growth, backlog, counts[-1]) if p else "PREHEAT"
    if len(t["stages"]) > 1:
        label = "DYNAMIC"
    blocks = len({r["height"] for r in tx if r["height"] >= 0})
    return dict(
        **meta,
        actual=actual,
        total=total,
        ratio=ratio,
        all_delay=delay(receipts),
        valid=counts[0] / elapsed,
        sent=len(tx),
        committed=committed,
        valid_n=counts[0],
        mvcc_n=counts[11],
        missing=counts[-1],
        all_confirmed=len(receipts),
        coverage=len(receipts) / len(tx),
        timeout=sum(r["timeout"] for r in tx),
        blocks=blocks,
        mean_size=committed / blocks,
        elapsed_s=elapsed,
        drain_s=max(0, last - stop) / 1000,
        pending=windows[-1]["pending"],
        peak=peak,
        delay=steady,
        delay_growth=growth,
        backlog=backlog,
        label=label,
        **usage(start, last),
    ), windows


def tables(folder, rows, partial=False):
    plan = read(folder / "plan.json")
    require(plan in list(batches()) and (partial or len(rows) == len(plan)), "Wrong sweep")
    heights, scores, windows = [], [], []
    previous = None
    for row in rows:
        out = folder / row["label"]
        t = read(out / "trial.json")
        require(
            read(out / "orderer.json")["mode"] == t["cutter"] and not row["switches"], "Deployment mismatch"
        )
        heights.append(boundaries(out, t, heights[-1] if heights else None))
        tx = list(read_tx(out))
        sizes = Counter(x["height"] for x in tx if x["height"] >= 0)
        if t["cutter"] == "rate3":
            local_v21.validate_cuts(list(records(out / "cuts.jsonl")), sizes, t)
        else:
            require(not (out / "cuts.jsonl").exists(), "Unexpected cuts")
        score, w = metrics(t, tx, samples(out), previous)
        previous = None if score["label"] in ("INVALID", "PREHEAT") else score["delay"]
        scores.append(score)
        windows.extend(w)
        print(
            t["policy"],
            t["scenario"],
            "total",
            round(score["total"], 2),
            "delay_s",
            score["all_delay"],
            score["label"],
            flush=True,
        )
    return {"trials": rows, "pairs": [], "heights": heights, "scores": scores, "windows": windows}


def campaign(first, last):
    require(1 <= first <= last <= len(ARMS), "Bad batch range")
    with lab.exclusive(), run.keep_awake():
        for i, plan in enumerate(batches(), 1):
            if first <= i <= last:
                folder = run.RUNS / f"{STUDY}-{i:02}"
                require(
                    folder.resolve().parent == run.RUNS and not folder.is_symlink(), "Unsafe result path"
                )
                run.RUNS.mkdir(exist_ok=True, parents=True)
                disk(run.RUNS)
                require(memory() > 250 * 2**20, "Insufficient memory")
                print(f"START {i}/{len(ARMS)} {plan[0]['policy']}", flush=True)
                with deployment(plan[0]):
                    run.execute_batch(folder, plan, [])
                print(f"FINISHED {i}/{len(ARMS)}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("plan", "run"))
    parser.add_argument("--first", type=int, default=1)
    parser.add_argument("--last", type=int, default=len(ARMS))
    args = parser.parse_args()
    if args.action == "plan":
        print(json.dumps(list(batches()), indent=2))
    else:
        campaign(args.first, args.last)
