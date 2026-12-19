"""Paired reporting for W3 with online capacity decisions."""
from audit import read, require
from feedback import FIXED, ONLINE


def tables_for(folder, rows, partial=False):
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
        require(partial or set(arms) == expected, "Incomplete comparison")
        for policy, base in arms.items():
            if "V1" in arms and policy != "V1":
                pairs.append(dict(scenario=name, rep=rep, seed=seed, target="V1", base=policy,
                                  validTPSDelta=arms["V1"]["validTPS"]-base["validTPS"],
                                  validDelta=arms["V1"]["valid"]-base["valid"]))
    return dict(trials=rows, pairs=pairs, changes=switches)
