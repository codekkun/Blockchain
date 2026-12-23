"""Independent Docker deployments for the 20-round Local-Rate feasibility study."""
import argparse
from collections import Counter, deque
from contextlib import contextmanager
import hashlib
import json
import os
import re

from audit import read, records, require
from dynamic import TRACES
from feedback import FIXED_CONFIG
import lab
from run import HERE, ROOT, RUNS, execute_batch, keep_awake, save, trial_dir

STUDY = "local-rate-01"
CUSTOM = {"Off-10": (10, "4s", "off"), "Off-50": (50, "200ms", "off"),
          "Local-Idle": (50, "200ms", "idle"), "Local-Rate": (50, "200ms", "rate")}
ORDERER = "orderer.example.com"
BINARY = ROOT / ".deps/local-rate/orderer-adaptive"


def schedule():
    arms = ["Fixed-50-50ms", "Local-Idle", "Dual", "Local-Rate", "Fixed-10", "Fixed-50-200ms"]
    design = [
        ("align", ["Fixed-10", "Off-10", "Off-50", "Fixed-50-200ms"], [[5, 100], [15, 100]]),
        ("sync", arms, [[4, 20], [12, 20], [16, 250], [2, 250]]),
        ("stagger", arms[::-1], [[4, 20], [12, 20], [16, 250], [2, 250]]),
        ("burst", ["Fixed-30", "Local-Rate", "V1", "Fixed-50-200ms"], [[15, 100], *TRACES["burst"]]),
    ]
    plan = []
    for i, (scenario, policies, stages) in enumerate(design):
        for p in policies:
            if p in CUSTOM:
                count, timeout, mode = CUSTOM[p]
            else:
                count, timeout = FIXED_CONFIG.get(p, (10, "100ms" if p == "Dual" else "4s"))
                mode = "official"
            plan.append(dict(study=STUDY, mode="W3", policy=p, scenario=scenario, cutter=mode,
                             count=count, timeout=timeout, seed=22122026+i, rep=1,
                             warmup=stages[0][0], checkVersions=True, stagger=scenario == "stagger",
                             stages=stages))
    return plan


@contextmanager
def deployment(mode):
    """Scope the additional Compose file to this one locked deployment."""
    require(not lab.NATIVE_CONFIG and mode in ("official", "off", "rate", "rate2", "idle", "rate30", "rate50", "rate3", "rate31"), "Use Compose")
    if mode == "official":
        yield
        return
    require(BINARY.is_file(), "Build the experiment binary first")
    old = os.environ.get("FEDCHAIN_CUTTER")
    commands = lab.COMPOSE[:], lab.TOOLS[:]
    try:
        os.environ["FEDCHAIN_CUTTER"] = mode
        opts = ["-f", str(HERE / "compose.adaptive.yaml")]
        lab.TOOLS[len(lab.COMPOSE):len(lab.COMPOSE)] = opts
        lab.COMPOSE.extend(opts)
        yield
    finally:
        lab.COMPOSE[:], lab.TOOLS[:] = commands
        if old is None:
            os.environ.pop("FEDCHAIN_CUTTER", None)
        else:
            os.environ["FEDCHAIN_CUTTER"] = old


def collect_cuts(out, trial):
    mode = trial["cutter"]
    binary = lab.output(*lab.COMPOSE, "exec", "-T", ORDERER, "sha256sum", "/usr/local/bin/orderer").split()[0]
    version = lab.output(*lab.COMPOSE, "exec", "-T", ORDERER, "orderer", "version")
    require("2.2.15" in version and "79c8cc2" in version, "Unexpected Orderer")
    save(out/"orderer.json", dict(mode=mode, binary=binary, version=version))
    if mode == "official":
        require("79c8cc2-local" not in version, "Expected official image")
        return
    require(binary == hashlib.sha256(BINARY.read_bytes()).hexdigest(), "Wrong binary mounted")
    log = lab.output(*lab.COMPOSE, "logs", "--no-color", "--no-log-prefix", ORDERER)
    require("FC_MODE "+mode in log, "Orderer mode not confirmed")
    start, end = [read(out/(s+".json"))["height"] for s in ("start", "end")]
    pattern = r"FC_CUT (\w+) (\d+) (\d+) (\w+) (true|false) \[([\d ]+)\]"
    if trial["study"] in ("local-rate-02", "local-rate-03", "cpu015-01", "cpu015-02"):
        from local_v2 import PARAMS
        expected = " ".join(str(trial["parameters"][k]) for k in PARAMS)
        require(f"FC_MODE {mode} {expected}" in log, "Unexpected actual controller parameters")
        pattern += r" \[([\d ]+)\] \[([\d ]+)\] \[([\d ]+)\]"
        if trial["study"] in ("local-rate-03", "cpu015-01", "cpu015-02"):
            pattern += r" \[([\d ]+)\]"
    with (out/"cuts.jsonl").open("w", encoding="utf8") as f:
        for m, h, stamp, why, high, arrivals, *vectors in re.findall(pattern, log):
            if start <= int(h) < end:
                require(m == mode, "Mixed modes")
                detail = {k:list(map(int, v.split())) for k,v in zip(("inflight","targets","delays","stalls"),vectors)}
                print(json.dumps(dict(height=int(h), at=int(stamp), reason=why, high=high=="true",
                                      arrivals=list(map(int, arrivals.split())), **detail)), file=f)


def replay_cuts(cuts, sizes, mode):
    """Replay the thresholds from nanosecond timestamps, independently of Go state."""
    recent = deque()
    high, last = False, 0
    changes = []
    require([c["height"] for c in cuts] == list(sizes), "Cutter/ledger height mismatch")
    for c in cuts:
        arrivals = c["arrivals"]
        require(0 < len(arrivals) == sizes[c["height"]] <= 50, "Cutter/ledger size mismatch")
        for index, t in enumerate(arrivals, 1):
            require(t >= last, "Orderer monotonic clock reversed")
            last = t
            if mode == "rate":
                recent.append(t)
                while t-recent[0] >= 200_000_000:
                    recent.popleft()
                state = len(recent) >= (16 if high else 24)
                if state != high:
                    changes.append(dict(at=t, high=state, height=c["height"], samples=len(recent)))
                    high = state
                if not high and index >= 10 and index < 50:
                    require(index == len(arrivals) and c["reason"] == "local10", "Missed low cut")
        require(c["high"] == high, "Rate replay mismatch")
        reason = c["reason"]
        require(reason in ("max", "local10", "timeout", "idle", "bytes"), "Unknown cut")
        if reason == "max":
            require(len(arrivals) == 50, "Incorrect maximum")
        elif reason == "local10":
            require(mode == "rate" and not high and len(arrivals) >= 10, "Incorrect count cut")
        elif reason == "idle":
            require(not high, "Idle active during high rate")
    return changes


def validate(out, trial):
    mode = trial["cutter"]
    info = read(out/"orderer.json")
    require(info["mode"] == mode, "Wrong runtime")
    if mode == "official":
        require(not (out/"cuts.jsonl").exists(), "Unexpected local decisions")
        return []
    cuts = list(records(out/"cuts.jsonl"))
    if mode == "off":
        require(not cuts, "Off produced decisions")
        return []
    sizes = Counter(r["height"] for r in records(out/"blocks.jsonl") if "org" in r)
    return replay_cuts(cuts, sizes, mode)


def run_campaign(name, first, last):
    require(re.fullmatch(r"[a-zA-Z0-9_-]+", name) and 1 <= first <= last <= 20, "Invalid campaign")
    with lab.exclusive(), keep_awake():
        for i, t in enumerate(schedule(), 1):
            if not first <= i <= last:
                continue
            folder = RUNS / f"{name}-{i:02d}"
            require(folder.resolve().parent == RUNS and not folder.is_symlink(), "Unsafe run path")
            out = trial_dir(folder, 1, t)
            print(f"[{i}/20] {t['scenario']} {t['policy']} {folder}", flush=True)
            with deployment(t["cutter"]):
                execute_batch(folder, [t], [])
            validate(out, t)
            print(f"FINISHED {i}/20", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["plan", "run"])
    parser.add_argument("label", nargs="?", default=STUDY)
    parser.add_argument("--first", type=int, default=1)
    parser.add_argument("--last", type=int, default=20)
    args = parser.parse_args()
    if args.action == "plan":
        print(json.dumps(schedule(), indent=2))
    else:
        run_campaign(args.label, args.first, args.last)
