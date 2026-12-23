"""Online policies and deterministic replay from observed Caliper counters only."""
import json
from audit import records, require

ONLINE = ("Feedback", "V1")
FIXED = {"Fixed-10": 10, "Fixed-30": 30, "Fixed-50": 50}
ALL_ONLINE = (*ONLINE, "Grace-30", "Dual")
FIXED_CONFIG = {name: (count, "4s") for name, count in FIXED.items()}
FIXED_CONFIG["Fixed-50-200ms"] = (50, "200ms")
FIXED_CONFIG["Fixed-20"] = (20, "4s")
for ms in (20, 50, 100):
    FIXED_CONFIG[f"Fixed-50-{ms}ms"] = (50, f"{ms}ms")
GRACE_MS = 25_000
MAX_GAP_MS = 1_500


def online_timeout(policy, count):
    if policy == "Dual":
        return {10: "100ms", 50: "200ms"}[count]
    return "4s"


def target(policy, current, rate, queued):
    if policy not in ALL_ONLINE:
        raise ValueError("Unknown feedback policy")
    if policy == "Dual":
        # Hysteresis keeps a noisy estimate near the threshold from flapping.
        return 50 if rate >= 125 else 10 if rate < 80 else current
    if rate < 125:
        return 10
    if queued > max(20, .12 * rate):
        return min(50, current + 10) if policy == "Feedback" else 50
    if queued < max(5, .04 * rate):
        return max(10, current - 10)
    return current


def read_samples(path):
    if not path.exists():
        return []
    lines = path.read_bytes().splitlines(keepends=True)
    return [tuple(map(int, line.split(b","))) for line in lines if line.endswith(b"\n")]


def snapshot(streams, tick):
    # Time cut is fixed before reading the first worker. Never use later samples.
    pairs = []
    for rows in streams:
        last = next((i for i in reversed(range(len(rows))) if rows[i][0] <= tick), None)
        if last is None or tick-rows[last][0] > 1500:
            return None
        first = next((i for i in range(last-1, -1, -1) if rows[i][0] <= rows[last][0]-2000), None)
        if first is None:
            return None
        pairs.append([first, last])
    return pairs


def metrics(streams, pairs, tick):
    require(len(pairs) == len(streams) == 10, "Incomplete worker observation")
    rate, q = 0., 0
    for rows, (first, last) in zip(streams, pairs):
        require(0 <= first < last < len(rows), "Missing worker history")
        a, b = rows[first], rows[last]
        require(0 <= tick-b[0] <= 1500 and b[0]-a[0] >= 2000 and b[0]-rows[first+1][0] < 2000,
                "Non-causal or stale sample")
        rate += 1000 * (b[1]-a[1]) / (b[0]-a[0])
        q += max(0, b[1]-b[2])
    return rate, q


class Controller:
    def __init__(self, policy, origin):
        self.policy = policy
        self.since = origin
        self.current = 10
        self.last = None
        self.hits = 0
        self.last_tick = self.last_high = None

    def missing(self):
        self.hits = 0
        self.last = None

    def observe(self, tick, rate, q, busy):
        if self.last_tick is not None and tick - self.last_tick > MAX_GAP_MS:
            self.missing()
        self.last_tick = tick
        proposed = target(self.policy, self.current, rate, q)
        if rate >= 125:
            self.last_high = tick
        elif (self.policy == "Grace-30" and self.current >= 30 and self.last_high is not None
              and tick - self.last_high < GRACE_MS):
            # Change only V1's low-rate downshift. Never grow while idle.
            proposed = 30
        self.hits = 0 if busy else self.hits+1 if self.last == proposed else 1
        self.last = proposed
        confirmations = 1 if self.policy == "Dual" and proposed == 50 else 2
        change = (not busy and proposed != self.current and self.hits >= confirmations and tick-self.since >= 5000)
        result = dict(tick=tick, rate=rate, queued=q, busy=busy, current=self.current,
                      target=proposed, change=change)
        if change:
            self.since = tick
            self.hits = 0
        return result


class Live:
    def __init__(self, out, policy, origin):
        self.files = [out / f"samples-{i}.csv" for i in range(10)]
        self.log = out / "observations.jsonl"
        self.control = Controller(policy, origin)
        self.next = origin + 2000

    def poll(self, tick, busy):
        if tick < self.next:
            return None
        self.next = tick + 500
        streams = [read_samples(f) for f in self.files]
        pairs = snapshot(streams, tick)
        if pairs:
            row = self.control.observe(tick, *metrics(streams, pairs, tick), busy)
        else:
            self.control.missing()
            row = dict(tick=tick, busy=busy, skipped="incomplete-worker-window")
        with self.log.open("a", encoding="utf8") as f:
            print(json.dumps(dict(row, samples=pairs)), file=f)
        return row["target"] if row.get("change") else None


def verify(out, trial, origin, stop, events):
    policy = trial["policy"]
    if trial.get("study") == "cpu015-02":
        from cpu015_v31 import verify
        verify(out, trial, origin, stop, events)
        return
    if trial.get("study") == "cpu015-01":
        from cpu015 import batches
        require(not events and any(trial in group for group in batches()), "Unexpected CPU015 trial or switch")
        return
    if trial.get("study") in ("local-rate-02", "local-rate-03"):
        if trial["study"] == "local-rate-03":
            from local_v21 import configuration
        else:
            from local_v2 import configuration
        require(not events and configuration(policy) == (trial["count"], trial["timeout"],
                trial["cutter"], trial["parameters"]), "Wrong V2 arm or configuration transaction")
        return
    if trial.get("study") == "local-rate-01" and trial["cutter"] != "official":
        from local_rate import CUSTOM
        require(not events and CUSTOM[policy] == (trial["count"], trial["timeout"], trial["cutter"]),
                "Wrong local configuration or unexpected online update")
        return
    if policy in FIXED_CONFIG:
        require(not events and (trial["count"], trial["timeout"]) == FIXED_CONFIG[policy],
                "Unexpected fixed arm configuration")
        return
    require(trial["timeout"] == online_timeout(policy, 10), "Unexpected block timeout")
    require(policy in ALL_ONLINE and trial["count"] == 10, "Unexpected online arm")
    streams = [read_samples(out / f"samples-{i}.csv") for i in range(10)]
    control = Controller(policy, origin)
    previous, index, pending = origin, 0, None
    last_valid = None
    for row in records(out / "observations.jsonl"):
        tick = row["tick"]
        require(previous < tick < stop, "Invalid decision clock")
        require(tick - previous >= 500, "Overlapping controller ticks")
        previous = tick
        if pending and not row["busy"]:
            require(pending["returned"] <= tick, "Decision made before switch returned")
            control.current = pending["count"]
            pending = None
        require(bool(pending) == row["busy"], "Inconsistent pending state")
        if "skipped" in row:
            require(row == dict(tick=tick, busy=bool(pending), skipped="incomplete-worker-window",
                                samples=None), "Unexpected skipped decision")
            control.missing()
            continue
        # Allow 2 s for initial history and startup jitter. Reject both a
        # truncated log and a tail of missing observations, even without switches.
        require(tick <= (origin + 4500 if last_valid is None else last_valid + MAX_GAP_MS),
                "Missing controller coverage")
        last_valid = tick
        rate, q = metrics(streams, row.pop("samples"), tick)
        require(row == control.observe(tick, rate, q, bool(pending)), "Policy replay differs")
        if row["change"]:
            require(index < len(events), "Decision without configuration")
            event = events[index]
            require((event["decision"], event["count"], event["timeout"]) ==
                    (tick, row["target"], online_timeout(policy, row["target"]))
                    and tick <= event["command"] <= event["returned"]
                    and event["command"] <= event["effective"] <= event["returned"]+1000,
                    "Switch timing or target mismatch")
            pending = event
            index += 1
    require(index == len(events) and last_valid is not None, "Missing online observations or decisions")
    require(stop - last_valid <= MAX_GAP_MS, "Missing controller tail")
