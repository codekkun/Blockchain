"""Run a real two-switch Fabric demonstration, or export a verified completed one."""
import argparse
import csv
from datetime import datetime, timezone
import json
from pathlib import Path
import re

from audit import read, require
import lab
from report import verified
from run import campaign, keep_awake, RUNS, schedule

FORMAT = "fedchain.switch.v1"


def pack(folder):
    """Whitelisted, relative numeric fields only. The page never reads raw SDK logs."""
    manifest = read(folder / "manifest.json")
    plan = read(folder / "plan.json")
    require(plan and plan == schedule("switch", plan[0]["seed"]), "Select a switch smoke test")
    require(manifest.get("backend") == "native" and re.fullmatch(r"[0-9a-f]{40}", manifest["git"]),
            "Use a native Linux measurement with a recorded revision")
    raw = verified(folder)[0]
    require(raw["n"] == 1800 and raw["switches"] == 2 and not raw["other"], "Unexpected demo run")
    out = folder / raw["label"]
    start = read(out / "origin")
    start_height, end_height = (read(out / f"{k}.json")["height"] for k in ("start", "end"))
    changes = [[e["block"], e["command"]-start, e["effective"]-start,
                e["count"], {"4s": 4000, "200ms": 200}[e["timeout"]]] for e in read(out / "switches.json")]
    requests = []
    with (out / "joined.csv").open(encoding="utf8", newline="") as f:
        for row in csv.DictReader(f):
            position = [None]*4
            if row["commit"]:
                position = [int(row["height"]), int(row["index"]), int(row["commit"])-start, int(row["code"])]
            requests.append([int(row["worker"]), int(row["seq"]), int(row["sent"])-start,
                             int(row["final"])-start, int(row["status"] == "success"), *position])
    require(len(requests) == 1800 and sum(r[-1] == 0 for r in requests) == raw["valid"], "Wrong demo count")
    return dict(format=FORMAT, revision=manifest["git"], modified=bool(manifest["dirty"]),
                seed=int(plan[0]["seed"]), startHeight=start_height, endHeight=end_height,
                changes=changes, requests=requests)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from-run", type=Path, help="export an existing audited native switch run instead")
    args = parser.parse_args()
    folder = args.from_run
    if folder is None:
        if not lab.NATIVE_CONFIG:
            parser.error("For a live test run bash experiments/linux.sh quick.py")
        label = datetime.now(timezone.utc).strftime("switch-%Y%m%d-%H%M%S-%f")
        folder = RUNS / label
        require(not folder.exists(), "Choose a fresh folder")
        with lab.exclusive(), keep_awake():
            campaign("switch", label, 42)
    data = pack(folder)
    dest = folder / "short-replay.json"
    require(not dest.is_symlink(), "Refusing a redirected output")
    temp = dest.with_suffix(".json.partial")
    with temp.open("x", encoding="utf8") as f:
        json.dump(data, f, separators=(",", ":"))
    temp.replace(dest)
    print(sum(t[-1] == 0 for t in data["requests"]), "/ 1800 笔登记有效")
    for block, cmd, effective, count, timeout in data["changes"]:
        print(f"配置块 #{block}，上限 {count} 笔，超时 {timeout} ms，下发至观察到生效 {effective-cmd} ms")
    print("在演示页的“实链短测”中导入", dest)


if __name__ == "__main__":
    main()
