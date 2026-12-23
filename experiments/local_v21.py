"""Local-Rate V2.1: old-seed diagnostics followed by an independent paired campaign."""

import json
from argparse import ArgumentParser
from collections import Counter, deque

import lab
import local_v2 as previous
from audit import read, records, require
from run import ROOT, RUNS, execute_batch, keep_awake

STUDY = "local-rate-03"
DEST = ROOT / "docs/results" / STUDY
SHORT = "Rate-V2-30"
LONG = "Rate-V2-50"
ARMS = ("Fixed-50-200ms", LONG, "Fixed-30", SHORT)
MS = 1_000_000


def configuration(policy):
    if policy not in (SHORT, LONG):
        return previous.configuration(policy)
    params = previous.configuration("Rate-V2")[-1]
    params["TARGET_FILL_MS"] = 0
    return 50, "200ms", "rate30" if policy == SHORT else "rate50", params


def trial(rep, scene, policy, diagnostic=False):
    t = previous.trial(rep, scene, "Rate-V2")
    count, timeout, mode, params = configuration(policy)
    t.update(
        study=STUDY,
        diagnostic=diagnostic,
        count=count,
        timeout=timeout,
        cutter=mode,
        parameters=params,
        policy=policy,
    )
    if not diagnostic:
        t["seed"] += 1_000_000
    return t


def batches():
    for policy in ("Sparse-3", "Rate-V2", LONG, SHORT):
        scenes = ["stagger"] if policy == "Sparse-3" else ["stagger", "burst"]
        yield [trial(5, s, policy, True) for s in scenes]
    # In the first four repetitions each treatment occupies every slot once.
    # Reverse the scenario and arm order for the final repetition.
    names = ("sync", "stagger", "burst", "fall")
    for j in range(5):
        order = ARMS[j:] + ARMS[:j] if j < 4 else ARMS[::-1]
        scenes = names[j:] + names[:j] if j < 4 else names[::-1]
        for policy in order:
            yield [trial(j + 1, s, policy) for s in scenes]


class Recovery:
    """Independent replay of the guarded modes, using unbounded arrival history within 2W."""

    def __init__(self, mode):
        require(mode in ("rate30", "rate50", "rate3", "rate31"), "Wrong guarded cutter")
        self.mode = mode
        self.history = deque()
        self.high = False
        self.hold = self.cut = self.last = None
        self.transitions = []
        self.events = []
        self.locked = False

    def step(self, t, flying, pause, j, start):
        require(flying >= 0 and pause >= 0 and (self.last is None or t >= self.last), "Bad arrival")
        gap = t - self.last if self.last is not None else 0
        self.last = t
        self.history.append(t)
        span = 1400 if self.mode == "rate31" else 400
        while self.history[0] <= t - span * MS:
            self.history.popleft()
        n = sum(at > t - 200 * MS for at in self.history)
        state = max(n, len(self.history) - n) >= 23 if self.high else n >= 32
        if self.mode == "rate31" and self.high:
            state = max(Counter((t - at) // (200 * MS) for at in self.history).values()) >= 23
        restart = self.high and gap >= 200 * MS and (flying > 0 or pause >= 200 * MS)
        close = self.cut is not None and t - self.cut < 30 * MS
        wave = self.mode in ("rate30", "rate50") and not state and j == 10 and t - start < 25 * MS and (flying > 0 or close)
        if restart or wave:
            self.hold = t + 200 * MS
            self.events.append((t, "restart" if restart else "wave", gap, pause, flying))
        state = state or self.locked or (self.hold is not None and t < self.hold)
        if state != self.high:
            self.transitions.append((t, state))
        self.high = state
        if self.mode == "rate31":
            return (50 if state else 10), 0
        if not state:
            return 10, 0 if self.mode == "rate3" and n >= 12 else 15
        if self.mode in ("rate50", "rate3"):
            return 50, 0
        self.locked |= flying >= 2
        return (50 if self.locked else 30), 0

    def emit(self, t):
        self.cut = t
        self.locked = False


def validate_cuts(cuts, sizes, t, events=None):
    mode = t["cutter"]
    require([c["height"] for c in cuts] == sorted(sizes), "Mismatched cut heights")
    for c in cuts:
        n = sizes[c["height"]]
        require(
            0 < n <= 50
            and all(len(c[k]) == n for k in ("arrivals", "targets", "delays", "inflight", "stalls"))
            and min(c["stalls"]) >= 0,
            "Missing flow-control telemetry",
        )
    if mode == "rate2":
        return previous.validate_cuts(cuts, sizes, t["parameters"])
    expected_params = configuration(LONG if mode in ("rate3", "rate31") else t["policy"])[-1]
    if mode == "rate31":
        expected_params.update(IDLE_MS=0, DOWN_WINDOWS=7)
    require(t["parameters"] == expected_params, "Changed guarded parameters")
    controller = Recovery(mode)
    for c in cuts:
        n = sizes[c["height"]]
        first = c["arrivals"][0]
        for j, (a, p, s, target, delay) in enumerate(
            zip(c["arrivals"], c["inflight"], c["stalls"], c["targets"], c["delays"]), 1
        ):
            expected = controller.step(a, p, s, j, first)
            require(expected == (target, delay), f"Target mismatch at {c['height']}:{j}")
            if j >= target or (controller.locked and a - first >= 120 * MS):
                require(j == n, "Missed early cut")
        reason = c["reason"]
        require(controller.high == c["high"] and c["at"] >= a, "Cut state/time mismatch")
        if reason == "idle":
            require(delay == 15 and n < target and c["at"] - a >= 15 * MS, "Idle cut")
        elif reason == "pressure":
            require(controller.locked and n < 50 and c["at"] - first >= 120 * MS, "Pressure deadline")
        elif reason == "max":
            require(n == 50, "Native maximum")
        elif reason in ("local10", "fill"):
            require(target <= n < 50 and (reason == "fill") == controller.high, "Bad local cut")
        elif reason == "timeout":
            require(n < target, "Late native timeout")
        else:
            require(reason == "bytes", "Unknown cut")
        controller.emit(c["at"])
    if events is not None:
        events.extend(controller.events)
    return controller.transitions


def validate_batch(folder, rows, partial=False):
    plan = read(folder / "plan.json")
    require(plan in list(batches()) and (partial or len(rows) == len(plan)), "Wrong batch")
    for row in rows:
        out = folder / row["label"]
        t = read(out / "trial.json")
        require(
            read(out / "orderer.json")["mode"] == t["cutter"] and row["switches"] == 0, "Wrong deployment"
        )
        sizes = Counter()
        for r in records(out / "blocks.jsonl"):
            require(r["index"] or r["blockBytes"] > 0, "Missing byte count")
            sizes[r["height"]] += 1
        if t["cutter"] != "official":
            validate_cuts(list(records(out / "cuts.jsonl")), sizes, t)
        else:
            require(not (out / "cuts.jsonl").exists(), "Unexpected local decisions")


def campaign(first, last):
    plan = list(batches())
    require(1 <= first <= last <= len(plan), "Bad batch interval")
    with lab.exclusive(), keep_awake():
        for j, group in enumerate(plan, 1):
            if not first <= j <= last:
                continue
            folder = RUNS / f"{STUDY}-{j:02d}"
            require(folder.resolve().parent == RUNS and not folder.is_symlink(), "Unsafe folder")
            t = group[0]
            print(f"START {j}/{len(plan)} r{t['rep']} {t['policy']}", flush=True)
            with previous.settings(t):
                execute_batch(folder, group, [])
            print(f"FINISHED {j}/{len(plan)}", flush=True)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("plan", "run"))
    parser.add_argument("--first", type=int, default=1)
    parser.add_argument("--last", type=int, default=24)
    args = parser.parse_args()
    if args.action == "plan":
        print(json.dumps(list(batches()), indent=2))
    else:
        campaign(args.first, args.last)
