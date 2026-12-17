"""Replay the observed single-key Fabric version checks for a complete W3/W4 campaign."""
import csv

from audit import audit, check_schedule, ledger, percentile, read, records, require
from run import preload


def check_version(tx, latest):
    """In block order, a successful write advances the key; a rejected write does not."""
    key = tx["org"]
    require(key in latest, f"Key not preloaded: {key}")
    version = (tx["readBlock"], tx["readIndex"])
    current = latest[key]
    position = (tx["height"], tx["index"])
    require(version <= current < position, f"Inconsistent version order for {key}")
    stale = version != current
    require(tx["code"] == (11 if stale else 0), f"Version check disagrees with ledger at {position}")
    if not stale:
        latest[key] = position
    return stale


def boundaries(out, trial, previous):
    start, end = (read(out / f"{p}.json") for p in ("start", "end"))
    if previous:
        changed = (trial["count"], trial["timeout"]) != (previous["count"], previous["timeout"])
        require(start["height"] == previous["endHeight"] + int(changed), f"Unexplained gap before {out.name}")
        key = "previousBlockHash" if changed else "currentBlockHash"
        require(start[key] == previous["endBlockHash"], f"Ledger changed before {out.name}")
    return dict(label=out.name, origin=read(out/"origin"), count=trial["count"], timeout=trial["timeout"],
                startHeight=start["height"], endHeight=end["height"],
                startBlockHash=start["currentBlockHash"], endBlockHash=end["currentBlockHash"])


def replay_interruption(out, trial, latest):
    """An excluded attempt may have committed a prefix of writes before the outage."""
    require(read(out / "trial.json") == trial, "Interrupted attempt used a different plan")
    clients = [r for path in out.glob("client-*.jsonl") for r in records(path)]
    check_schedule(clients, trial, read(out / "origin"))
    sent = {r["txid"]: r for r in clients}
    txs, events, sizes = ledger(out, trial)
    require(not events, "Review configuration changes during the interruption")
    for txid, tx in txs.items():
        r = sent[txid]
        require((tx["hash"], tx["org"], tx["round"], tx["planned"]) ==
                (r["hash"], r["org"], r["seq"], r["planned"]), "Unexpected interrupted transaction")
        check_version(tx, latest)
    return dict(label=out.name, requests=len(clients), blocks=len(sizes), inBlock=len(txs),
                valid=sum(t["code"] == 0 for t in txs.values()), includedInPerformance=False)


def verify_versions(folder, rows):
    """Keep setup out of the 12 measured trials and verify every read, including failed ones."""
    setup = []
    chain = []
    latest = {}
    expected = preload(read(folder / "preload-W3/trial.json")["seed"])
    for trial in expected:
        out = folder / ("preload-" + trial["mode"])
        require(read(out / "trial.json") == trial, "Incorrect key preload plan")
        data = audit(out)
        require(read(out / "result.json") == data, "Key preload result changed")
        setup.append(data)
        chain.append(boundaries(out, trial, chain[-1] if chain else None))
        for tx in records(out / "blocks.jsonl"):
            require(tx["code"] == 0 and tx["org"] not in latest, "Invalid or duplicate setup key")
            latest[tx["org"]] = (tx["height"], tx["index"])

    diagnostics, payloads, excluded = [], {}, []
    for row in rows:
        out = folder / row["label"]
        trial = read(out / "trial.json")
        for previous in sorted(folder.glob("interrupted-" + out.name + "-*")):
            if not (previous / "start.json").exists():
                continue
            chain.append(boundaries(previous, trial, chain[-1]))
            excluded.append(replay_interruption(previous, trial, latest))
        current = boundaries(out, trial, chain[-1])
        chain.append(current)
        require(row["blocks"] == current["endHeight"]-current["startHeight"], "Unexpected block count")
        stale = checked = 0
        for tx in records(out / "blocks.jsonl"):
            stale += check_version(tx, latest)
            key = (row["rep"], tx["hash"])
            if key in payloads:
                require(payloads[key] == tx["argBytes"], f"Argument size changed for {key}")
                checked += 1
            payloads[key] = tx["argBytes"]
        require(stale == row["mvcc"], "Stale-read total disagrees with ledger")
        start = current["origin"] + trial["warmup"]*1000
        stop = start + round(row["seconds"]*1000)
        with (out / "joined.csv").open(encoding="utf8", newline="") as src:
            clients = list(csv.DictReader(src))
        valid = [r for r in clients if r["result"] == "valid"]
        latencies = [int(r["commit"])-int(r["sent"]) for r in valid if start <= int(r["sent"]) < stop]
        diagnostics.append(dict(label=out.name, mode=row["mode"], count=row["count"], rep=row["rep"],
                                uniqueKeys=row["uniqueKeys"], reads=row["versionedReads"], staleReads=stale,
                                matchedSizeChecks=checked, successReceipts=row["clientSuccessWindow"],
                                validSentInWindow=len(latencies), commitP95Ms=percentile(latencies, 95),
                                validAfterStop=sum(int(r["commit"]) >= stop for r in valid),
                                inBlockAfterStop=sum(bool(r["commit"]) and int(r["commit"]) >= stop for r in clients)))
    return {"preload": setup, "heights": chain, "versions": diagnostics, "excluded": excluded}
