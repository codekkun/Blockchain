"""Paired reporting for W3 with online capacity decisions."""
from audit import read, records, require
from feedback import FIXED, ONLINE
from versions import boundaries, check_version


def replay_batch(folder, rows):
    """Gate both ledger cleanup and offline publication on the same checks."""
    latest, prior, heights = {}, None, []
    for row in rows:
        out = folder / row["label"]
        trial = read(out / "trial.json")
        h = boundaries(out, trial, prior)
        require(h["endHeight"] - h["startHeight"] == row["blocks"] + row["switches"], "Block count")
        stale = reads = 0
        for tx in records(out / "blocks.jsonl"):
            if "org" in tx:
                # No history before the first observed read is assumed available.
                latest.setdefault(tx["org"], (tx["readBlock"], tx["readIndex"]))
                stale += check_version(tx, latest)
                reads += 1
        require(stale == row["mvcc"] and reads == row["versionedReads"], "Version replay failed")
        heights.append(dict(batch=folder.name, stale=stale, **h))
        events = read(out / "switches.json")
        final = events[-1] if events else trial
        prior = dict(h, count=final["count"], timeout=final["timeout"])
    return heights


def tables_for(folder, rows, partial=False):
    trial = read(folder / rows[0]["label"] / "trial.json")
    study = trial.get("study")
    if study == "cpu015-02":
        from cpu015_v31 import tables
        return tables(folder, rows, partial)
    if study == "cpu015-01":
        from cpu015 import tables
        return tables(folder, rows, partial)
    if study in ("local-rate-02", "local-rate-03"):
        if study == "local-rate-03":
            from local_v21 import validate_batch
        else:
            from local_v2 import validate_batch
        validate_batch(folder, rows, partial)
        return dict(trials=rows, pairs=[], heights=replay_batch(folder, rows))
    if study == "local-rate-01":
        from local_rate import validate
        require(len(rows) == 1, "Local-rate requires one deployment per trial")
        validate(folder / rows[0]["label"], trial)
        return dict(trials=rows, pairs=[], heights=replay_batch(folder, rows))
    target = "Dual" if study in ("rush-01", "short-01") else "Grace-30" if study else "V1"
    switches = []
    sets = {}
    for row in rows:
        arms = sets.setdefault((row["scenario"], row["rep"], row["seed"]), {})
        require(row["policy"] not in arms, "Duplicate policy")
        arms[row["policy"]] = row
        out = folder / row["label"]
        origin = read(out / "origin")
        for e in read(out / "switches.json"):
            switches.append(dict(label=out.name, policy=row["policy"], origin=origin, **e))
    if not partial and rows[0]["scenario"] == "probe":
        require(all(r["switches"] >= 2 for r in rows), "Probe missed a switch")
    pairs = []
    for (name, rep, seed), arms in sets.items():
        expected = set(ONLINE) if name == "probe" else set(ONLINE) | set(FIXED)
        if study in ("rush-01", "short-01"):
            from rush import CHALLENGE, POLICIES, SHORT
            expected = set(SHORT if study == CHALLENGE else POLICIES)
        elif study:
            from study import POLICIES
            expected = set(POLICIES)
        require(partial or set(arms) == expected, "Incomplete comparison")
        for policy, base in arms.items():
            if target in arms and policy != target:
                pairs.append(dict(scenario=name, rep=rep, seed=seed, target=target, base=policy,
                                  validTPSDelta=arms[target]["validTPS"]-base["validTPS"],
                                  validDelta=arms[target]["valid"]-base["valid"]))
    result = dict(trials=rows, pairs=pairs, changes=switches)
    if not partial:
        result["heights"] = replay_batch(folder, rows)
    return result
