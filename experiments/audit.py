"""Join Caliper requests with QSCC transactions and Org1 peer commit times."""
from collections import Counter
from datetime import datetime, timezone
from heapq import heappop, heappush
import csv
import hashlib
import json
import math
from pathlib import Path
import re
import sys


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def records(path):
    with path.open(encoding="utf8") as src:
        for line in src:
            yield json.loads(line)


def percentile(values, p):
    if not values:
        return None
    return sorted(values)[math.ceil(len(values)*p/100)-1]


def check_schedule(clients, trial, origin):
    # Independently reconstruct worker quotas and JS Math.round offsets.
    offsets = []
    start = origin
    for seconds, rate in trial["stages"]:
        require(seconds > 0 and rate > 0 and seconds*rate % 10 == 0, "Bad stage")
        offsets.extend((start, i, rate) for i in range(seconds*rate//10))
        start += seconds * 1000
    seen = set()
    for r in clients:
        w, j = r["worker"], r["seq"]
        require(0 <= w < 10 and 1 <= j <= len(offsets) and (w, j) not in seen, "Bad worker quotas")
        seen.add((w, j))
        if trial["mode"] == "W4":
            require(j <= 4095, "W4 key range exceeded")
            org = "w" + (str(w) if w else "") + f"{j:03x}"
        else:
            key = {"W1": j % 10, "W2": (w+j) % 10, "W3": 10*w+j%10}[trial["mode"]]
            org = f"org{key}"
        rid = hashlib.sha256(f"{trial['seed']}/{w}/{j}".encode()).hexdigest()[:24]
        base, slot, rate = offsets[j-1]
        shift = w if trial.get("stagger") else 0
        expected = base + math.floor((slot*10+shift)*1000/rate + .5)
        require((r["org"], r["planned"], r["hash"]) == (org, expected, rid),
                f"Schedule mismatch at worker {w}, request {j}")
    require(len(seen) == len(offsets)*10, "Lost request records")
    if trial["mode"] == "W4":
        require(len({r["org"] for r in clients}) == len(clients), "W4 reused a key within a trial")


def ledger(out, trial):
    start, end = (int(read(out / f"{name}.json")["height"]) for name in ("start", "end"))
    times = {}
    for stamp, height, n in re.findall(
        r"(\d+-\d+-\d+ \d+:\d+:\d+\.\d+) UTC .*?\[mychannel\] Committed block \[(\d+)\] with (\d+)",
        (out / "peer.log").read_text()):
        h = int(height)
        if start <= h < end:
            require(h not in times, f"Repeated block timestamp {h}")
            ts = datetime.fromisoformat(stamp).replace(tzinfo=timezone.utc)
            times[h] = round(ts.timestamp()*1000), int(n)
    require(set(times) == set(range(start, end)), "Missing Peer timestamps")
    if (out / "clock.json").exists() or (out / "observed.jsonl").exists():
        clock = read(out / "clock.json")
        require(clock["source"] == "org1-log-receipt", "Unknown commit clock")
        stamps = list(records(out / "observed.jsonl"))
        require([h for h, _ in stamps] == list(range(start, end)), "Incomplete commit observations")
        require(all(isinstance(t, int) and t > 0 for _, t in stamps) and
                all(x[1] <= y[1] for x, y in zip(stamps, stamps[1:])), "Invalid monotonic timestamps")
        times = {h: (stamp, times[h][1]) for h, stamp in stamps}
    events = read(out / "events.json")
    active, event_index = trial["count"], 0
    seen, sizes, txs = set(), Counter(), {}
    for row in records(out / "blocks.jsonl"):
        h = row["height"]
        require(h == start + len(seen) - int(h in seen), f"Out of order block {h}")
        seen.add(h)
        committed, count = times[h]
        row["commit"] = committed
        if "count" in row:
            require(count == 1 and row["code"] == 0 and event_index < len(events), f"Unexpected config {h}")
            event = events[event_index]
            require(all(event[k] == row[k] for k in ("count", "timeout"))
                    and event["block"] == h, f"Wrong config at {h}")
            event["effective"] = committed
            active = row["count"]
            event_index += 1
            continue
        require(row["index"] == sizes[h] and count <= active and row["code"] in range(256),
                f"Bad size, position or validation code at {h}")
        require(row["txid"] not in txs, f"Duplicate ledger ID at {h}")
        sizes[h] += 1
        txs[row["txid"]] = row
    require(event_index == len(events) and seen == set(times), "Missing blocks or configuration")
    require(all(n == times[h][1] for h, n in sizes.items()), "Missing transactions")
    return txs, events, sizes


def errors(lines):
    # The v2 connector drops the original exception in TxStatus. Only classify a
    # failure as pre-order if the matching per-request log proves it.
    timed_out, rejected, mismatch = set(), set(), set()
    previous = None
    for line in lines:
        if previous and "message=Peer endorsements do not match" in line:
            mismatch.add(previous)
        previous = None
        head = re.search(r"using arguments \[(?:org\d+|w[0-9a-f]{3,4}),([0-9a-f]{24}),", line)
        if not head:
            continue
        exception = line.partition("with error: ")[2]
        if "TimeoutError" in exception:
            timed_out.add(head[1])
        if ("No valid responses from any peers" in exception or
                "DiscoveryService: fedchain error:" in exception):
            rejected.add(head[1])
            previous = head[1]
    return timed_out, rejected, mismatch


def reconcile(clients, txs, lines):
    timeout, rejected, mismatch = errors(lines)
    ids, requests = set(), set()
    for r in clients:
        txid, rid = r["txid"], r["hash"]
        require(re.fullmatch("[0-9a-f]{64}", txid) and txid not in ids, f"Bad client txid {txid}")
        require(rid not in requests and r["status"] in ("success", "failed"), f"Bad request {rid}")
        require(r["final"] >= r["sent"], "Client clock regression")
        requests.add(rid)
        ids.add(txid)
        r["timeout"] = rid in timeout
        r["endorsementMismatch"] = rid in mismatch
        tx = txs.get(txid)
        if tx:
            require(rid not in rejected, f"Rejected request found in block {txid}")
            require((tx["org"], tx["hash"], tx["round"]) == (r["org"], rid, r["seq"]),
                    f"Request arguments do not match ledger for {txid}")
            if "planned" in tx:
                require(tx["planned"] == r["planned"], f"Timestamp mismatch for {txid}")
            r["result"] = {0: "valid", 11: "mvcc"}.get(tx["code"], "other")
            for k in ("height", "index", "commit", "code"):
                r[k] = tx[k]
        else:
            r["result"] = "not_in_block" if rid in rejected else "unknown"
        require(r["status"] != "success" or r["result"] == "valid", f"Unconfirmed success {txid}")
    require(txs.keys() <= ids, "Foreign transaction in audit range")
    require((timeout | rejected) <= requests, "Unmatched gateway errors")
    return Counter(r["result"] for r in clients)


def contention(clients, txs, begin, stop):
    # Client in-flight requests are an observation, not the orderer's queue.
    outstanding = Counter()
    deadlines = []
    overlaps = peak = same_peak = 0
    for r in sorted(clients, key=lambda r: r["sent"]):
        while deadlines and deadlines[0][0] <= r["sent"]:
            _, key = heappop(deadlines)
            outstanding[key] -= 1
        key = r["org"]
        overlaps += outstanding[key] > 0
        outstanding[key] += 1
        heappush(deadlines, (r["final"], key))
        peak = max(peak, len(deadlines))
        same_peak = max(same_peak, outstanding[key])

    start_q, end_q = [sum(r["sent"] < t <= r["final"] for r in clients) for t in (begin, stop)]
    # UpdateLocalModel reads and writes only the org key. A stale read without a
    # prior valid write in the block requires a version change in an earlier block.
    last_valid = {}
    same = cross = 0
    for tx in txs.values():  # ledger() preserves block and transaction order
        key, h = tx["org"], tx["height"]
        if tx["code"] == 0:
            require(last_valid.get(key) != h, f"Two valid same-key writes at {h}")
            last_valid[key] = h
        elif tx["code"] == 11:
            if last_valid.get(key) == h:
                same += 1
            else:
                cross += 1
    return dict(keyOverlaps=overlaps, peakSameKey=same_peak, mvccSameBlock=same, mvccCrossBlock=cross,
                peakQ=peak, startQ=start_q, endQ=end_q, growthPerSec=(end_q-start_q)*1000/(stop-begin))


def resources(out, begin, stop):
    samples = list(records(out / "resources.jsonl"))
    require(samples, "Missing resource samples")
    require(all(0 < b["time"]-a["time"] <= 10000 for a, b in zip(samples, samples[1:])),
            "Resource clock jumped or sampling paused for over 10 s; check for standby")
    height = "ledger_blockchain_height"
    lag = max(s["orderer"][height] - min(s["peer1"][height], s["peer2"][height]) for s in samples)
    result = dict(peakLagBlocks=max(0, int(lag)), minFreeGiB=min(s["free"] for s in samples)/2**30)
    window = [s for s in samples if begin <= s["time"] < stop]
    for name in ("orderer", "peer1", "peer2"):
        result[name+"PeakMiB"] = max(s[name]["process_resident_memory_bytes"] for s in samples)/2**20
        result[name+"Cores"] = None
        if len(window) >= 2:
            elapsed = (window[-1]["time"]-window[0]["time"])/1000
            cpu = "process_cpu_seconds_total"
            result[name+"Cores"] = (window[-1][name][cpu] - window[0][name][cpu])/elapsed
    result["meanFillMs"] = None
    if len(window) >= 2:
        def delta(metric):
            key = "blockcutter_block_fill_duration_" + metric
            return window[-1]["orderer"][key]-window[0]["orderer"][key]
        n = delta("count")
        if n > 0:
            result["meanFillMs"] = delta("sum")*1000/n
    return result


def check_totals(totals, successful, failed):
    """Check the round and benchmark rows separately against the client log."""
    require(totals, "Missing Caliper totals")
    for i, row in enumerate(totals, 1):
        require(len(row) >= 9, "Truncated Caliper totals")
        pair = int(row[2]), int(row[3])
        require(pair == (successful, failed),
                f"Caliper totals disagree (row {i}, success/failed): "
                f"Caliper {pair[0]}/{pair[1]}, clients {successful}/{failed}")


def audit(out):
    trial = read(out / "trial.json")
    origin = read(out / "origin")
    begin = origin + trial["warmup"] * 1000
    duration = sum(s for s, _ in trial["stages"])
    stop = origin + duration * 1000
    seconds = (stop - begin) / 1000
    require(seconds > 0, "Empty observation window")
    txs, events, sizes = ledger(out, trial)
    if trial.get("checkVersions"):
        first = read(out / "start.json")["height"]
        for tx in txs.values():
            require(tx["readBlock"] is not None and tx["readIndex"] is not None, "Missing preloaded key")
            if trial["mode"] == "W4":
                require(tx["readBlock"] < first, "W4 read a key modified within this trial")
    switches = trial.get("switches", [])
    if "policy" in trial:
        from feedback import verify
        require(not switches, "Online runs must not schedule switches")
        verify(out, trial, origin, stop, events)
    else:
        require(len(events) == len(switches), "Unexpected number of switches")
    for (offset, count, timeout), event in zip(switches, events):
        require((event["count"], event["timeout"]) == (count, timeout)
                and origin + offset*1000 <= event["decision"] <= event["command"] <= event["returned"]
                and event["decision"] < stop, "Switch differs from plan")
    clients = [r for f in sorted(out.glob("client-*.jsonl")) for r in records(f)]
    check_schedule(clients, trial, origin)
    expected = sum(s*r for s, r in trial["stages"])
    totals = []
    def capture(lines):
        for line in lines:
            if line.startswith("| upload"):
                totals.append(line.split("|"))
            yield line
    with (out / "caliper.log").open(encoding="utf8", errors="replace") as log:
        counts = reconcile(clients, txs, capture(log))
    if (out / "clock.json").exists():
        require(all(r.get("commit", r["sent"]) >= r["sent"] for r in clients),
                "Commit observation preceded client submission")
    successful = sum(r["status"] == "success" for r in clients)
    check_totals(totals, successful, len(clients)-successful)
    result = totals[0]
    require(sum(counts.values()) == expected, "Conservation of requests failed")
    window = [r for r in clients if begin <= r["sent"] < stop]
    commits = [r for r in txs.values() if begin <= r["commit"] < stop]
    latency = [r["final"]-r["sent"] for r in window if r["status"] == "success"]
    with (out / "joined.csv").open("w", newline="", encoding="utf8") as dest:
        columns = ["worker","seq","hash","org","planned","sent","final","txid","status","timeout","endorsementMismatch",
                   "height","index","commit","code","result"]
        writer = csv.DictWriter(dest, fieldnames=columns)
        writer.writeheader()
        writer.writerows(sorted(clients, key=lambda r: r["sent"]))
    (out / "switches.json").write_text(json.dumps(events, indent=2))
    data = dict(label=out.name, mode=trial["mode"], count=trial["count"], timeout=trial["timeout"],
                seed=trial["seed"], n=expected, seconds=seconds, valid=counts["valid"], mvcc=counts["mvcc"],
                other=counts["other"], notInBlock=counts["not_in_block"], unknown=counts["unknown"],
                endorsementMismatch=sum(r["endorsementMismatch"] for r in clients),
                clientFailed=len(clients)-successful, clientSuccessWindow=len(latency),
                timeouts=sum(r["timeout"] for r in clients),
                timeoutsValid=sum(r["timeout"] and r["result"] == "valid" for r in clients),
                caliperTPS=float(result[8]), sentTPS=len(window)/seconds, blockTPS=len(commits)/seconds,
                validTPS=sum(r["code"] == 0 for r in commits)/seconds,
                p50Ms=percentile(latency,50), p95Ms=percentile(latency,95),
                sendLagP95Ms=percentile([r["sent"]-r["planned"] for r in clients],95),
                waitMs=max(0, max(r["final"] for r in clients)-stop),
                blocks=len(sizes), switches=len(events), avgBlockSize=len(txs)/len(sizes) if sizes else None)
    require(data["unknown"] == 0, f"{data['unknown']} unresolved transactions; inspect joined.csv")
    if "policy" in trial:
        data.update(policy=trial["policy"], scenario=trial["scenario"])
    if trial.get("preload"):
        require(data["valid"] == expected, "Incomplete key preload")
    if trial.get("checkVersions"):
        data["uniqueKeys"] = len({r["org"] for r in clients})
        data["versionedReads"] = len(txs)
        data["argumentBytes"] = sum(t["argBytes"] for t in txs.values())
    require(data["valid"] and commits, "No valid transactions or observed commits; inspect discovery and endorsements")
    data.update(contention(clients, txs, begin, stop))
    if (out / "resources.jsonl").exists() or "rep" in trial:
        data.update(resources(out, begin, stop))
    data.update(validPct=100*data["valid"]/expected, mvccPct=100*data["mvcc"]/expected,
                timeoutPct=100*data["timeouts"]/expected, failPct=100*data["clientFailed"]/expected,
                drainMs=max(0, max(r["commit"] for r in txs.values())-stop))
    return data


if __name__ == "__main__":
    for name in sys.argv[1:]:
        print(json.dumps(audit(Path(name)), indent=2))
