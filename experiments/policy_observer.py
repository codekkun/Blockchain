"""Org1 filtered-delivery and client observations for the KUN v1 contract."""

import json
import subprocess
import sys
import time
from contextlib import contextmanager
from types import SimpleNamespace

import lab
from audit import read, records, require

sys.path.insert(0, str(lab.ROOT))
from algorithms.strategy_1.v001.policy import Policy

WINDOW = 2000
INTERVAL = 1000
LAG = 100


class Tail:
    def __init__(self, path):
        self.path = path
        self.pos = 0

    def pull(self):
        if not self.path.exists():
            return
        with self.path.open("rb") as f:
            f.seek(self.pos)
            for line in f:
                if not line.endswith(b"\n"):
                    break
                self.pos += len(line)
                yield json.loads(line)


def observation(sent, done, ledger, end):
    begin = end - WINDOW
    inputs = sum(begin <= at < end for at in sent)
    output = sum(begin <= at < end for at in ledger.values())
    pending = sum(at < end for at in sent) - sum(at < end for at, _, _ in done)
    delays = [
        at - start
        for at, start, txid in done
        if begin <= at < end and ledger.get(txid, end) < end and at - start < 60000
    ]
    return {
        "current_tps": inputs / 2,
        "throughput": output / 2,
        "latency": sum(delays) / len(delays) / 1000 if delays else None,
        "pending_tx": pending,
    }


class Live:
    def __init__(self, out, proc, height):
        self.proc = proc
        self.out = out
        self.first = height
        self.issued = [Tail(out / f"issued-{i}.jsonl") for i in range(10)]
        self.finished = [Tail(out / f"client-{i}.jsonl") for i in range(10)]
        self.blocks = Tail(out / "peer-feed.jsonl")
        self.ids = {}
        self.sent = []
        self.done = []
        self.control = SimpleNamespace(current=10)
        self.policy = Policy()

    def start(self, origin):
        self.next = origin + WINDOW + LAG
        self.policy.reset()

    def poll(self, tick, busy):
        if tick < self.next:
            return
        self.next = tick + INTERVAL
        require(self.proc.poll() is None, "Peer observation stream closed")
        for f in self.issued:
            self.sent.extend(at for _, at in f.pull())
        for f in self.finished:
            self.done.extend((r["final"], r["sent"], r["txid"]) for r in f.pull())
        for h, at, ids in self.blocks.pull():
            if h >= self.first:
                for txid in ids:
                    self.ids.setdefault(txid, at)
        end = tick - LAG
        values = observation(self.sent, self.done, self.ids, end)
        values["current_size"] = self.control.current
        ok = all(f.pos for f in self.issued) and values["pending_tx"] >= 0
        # A submitted configuration is confirmed by platform readback before
        # another decision is allowed. Keep collecting while it is in flight.
        target = self.policy.select_block_size(**values) if ok and not busy else self.control.current
        require(type(target) is int and target in (10, 20, 30, 40, 50), "Illegal policy return")
        row = {"tick": tick, "end": end, "busy": busy, "ok": ok, "values": values, "target": target}
        with (self.out / "decisions.jsonl").open("a", encoding="utf8") as f:
            print(json.dumps(row), file=f)
        if target != self.control.current:
            return target


@contextmanager
def feed(out, first):
    cmd = ["node", str(lab.HERE / "blocks.js"), "--feed", str(first)]
    with (out / "feed.log").open("wb") as f:
        p = subprocess.Popen(
            cmd,
            env=lab.node_env(FC_DIR=str(out)),
            stdin=subprocess.PIPE,
            stdout=f,
            stderr=subprocess.STDOUT,
        )
        try:
            deadline = time.monotonic() + 35
            while not (out / "peer-feed.jsonl").exists():
                require(
                    p.poll() is None and time.monotonic() < deadline,
                    f"Missing Org1 feed, inspect {out / 'feed.log'}",
                )
                time.sleep(0.1)
            yield Live(out, p, first)
        finally:
            p.stdin.close()
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                p.terminate()
                p.wait(timeout=5)


def replay(decisions, events, origin):
    p = Policy()
    p.reset()
    changes = []
    last = origin + WINDOW + LAG - INTERVAL
    for d in decisions:
        v = d["values"]
        require(d["tick"] - last >= INTERVAL and d["end"] == d["tick"] - LAG, "Decision schedule changed")
        last = d["tick"]
        current = 10
        for event in events:
            if event["returned"] <= last:
                current = event["count"]
        if d["busy"]:
            require(any(e["decision"] < last <= e["returned"] + 500 for e in events), "Phantom change")
        else:
            require(v["current_size"] == current, "Wrong readback")
        target = v["current_size"] if not d["ok"] or d["busy"] else p.select_block_size(**v)
        require(target == d["target"], "Advice differs from replay")
        if target != v["current_size"]:
            changes.append((last, target))
    require(changes == [(e["decision"], e["count"]) for e in events], "Action history differs")
    for e in events:
        require(
            e["timeout"] == "4s" and e["decision"] <= e["command"] <= e["returned"] and e["online"],
            "Invalid configuration timing",
        )


def verify(out, t, origin, events):
    first = read(out / "start.json")["height"]
    final = read(out / "end.json")["height"]
    expected = {}
    for block in records(out / "blocks.jsonl"):
        if "txid" in block:
            expected[block["txid"]] = block["height"]
    ids = {}
    observed = {}
    for h, at, txids in records(out / "peer-feed.jsonl"):
        if first <= h < final:
            for txid in txids:
                ids.setdefault(txid, at)
                observed[txid] = h
    require(observed == expected, "Filtered Org1 feed differs from business ledger")
    decisions = list(records(out / "decisions.jsonl"))
    require(decisions, "No external observations")
    replay(decisions, events, origin)
    sent = []
    done = []
    for i in range(10):
        inputs = dict(records(out / f"issued-{i}.jsonl"))
        sent.extend(inputs.values())
        for r in records(out / f"client-{i}.jsonl"):
            require(inputs.pop(r["seq"]) == r["sent"], "Wrong live input timestamp")
            done.append((r["final"], r["sent"], r["txid"]))
        require(not inputs, "Missing completion")
    for d in decisions:
        v = observation(sent, done, ids, d["end"])
        d["recomputed"] = v
        d["match"] = all(d["values"][k] == v[k] for k in v)
    # A delayed file append can cause a historical difference. Never rewrite
    # the measurements actually seen by the policy with post-trial data.
    return decisions
