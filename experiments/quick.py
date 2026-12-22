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
from run import execute_batch, keep_awake, RUNS, save, schedule, trial_dir

FORMAT = "fedchain.switch.v1"
ORG = r"org(?:0|[1-9][0-9]?)"


def check_model(out, source):
    """Compare two world-state query results to the final valid updates in ledger order."""
    org = source["org"]
    require(re.fullmatch(ORG, org) and len(source["answers"]) == 2, "Expected a W3 key and two peers")
    with (out / "joined.csv").open(encoding="utf8", newline="") as f:
        valid = sorted((r for r in csv.DictReader(f) if r["org"] == org and r["code"] == "0"),
                       key=lambda r: (int(r["height"]), int(r["index"])))
    require(len(valid) >= 2, "Need two valid updates to verify the predecessor")
    versions = []
    for r in valid[-2:]:
        require(re.fullmatch(r"[a-f0-9]{24}", r["hash"]), "Invalid synthetic model ID")
        versions.append(dict(height=int(r["height"]), index=int(r["index"]), seq=int(r["seq"]), id=r["hash"]))
    current, previous = versions[-1]["id"], versions[-2]["id"]
    replies = []
    require(source["answers"][0] == source["answers"][1], "Peer model queries disagree")
    for peer, answer in enumerate(source["answers"], 1):
        block = answer["localModelBlock"]
        require(answer["curHashId"] == current and answer["round"] == versions[-1]["seq"] and
                block["organization"] == org and block["modelType"] == "local" and
                block["prevHashId"] == previous and block["timestamp"] == valid[-1]["planned"] and
                block["modelUrl"] == f"./{org}/{current}" + "_"*(2*(5-len(org))) and
                len(answer["sparseVector"]) == 100, "Stored model differs from the last valid updates")
        replies.append(dict(peer=peer, current=answer["curHashId"], previous=block["prevHashId"],
                            seq=answer["round"]))
    return dict(org=org, versions=versions, replies=replies)


def query_model(out, org):
    """Read both peers while the campaign still owns its network, after timed work and audit."""
    require(re.fullmatch(ORG, org), "Invalid organization key")
    end = read(out / "end.json")
    require(lab.status() == end, "Ledger changed before readback")
    answers = [json.loads(lab.output(*lab.TOOLS, "model", str(peer), org)) for peer in (1, 2)]
    require(lab.status() == end, "Ledger changed during readback")
    source = dict(org=org, answers=answers)
    check_model(out, source)
    save(out / "readback.json", source)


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
    data = dict(format=FORMAT, revision=manifest["git"], modified=bool(manifest["dirty"]),
                seed=int(plan[0]["seed"]), startHeight=start_height, endHeight=end_height,
                changes=changes, requests=requests)
    if (out / "readback.json").exists():
        data["model"] = check_model(out, read(out / "readback.json"))
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--from-run", type=Path, help="export an existing audited native switch run instead")
    mode.add_argument("--org", help="read both peers for this logical organization key (default org21)")
    args = parser.parse_args()
    folder = args.from_run
    if folder is None:
        if not lab.NATIVE_CONFIG:
            parser.error("For a live test run bash experiments/linux.sh quick.py")
        org = args.org or "org21"
        if not re.fullmatch(ORG, org):
            parser.error("Choose one logical organization from org0 to org99")
        label = datetime.now(timezone.utc).strftime("switch-%Y%m%d-%H%M%S-%f")
        folder = RUNS / label
        require(not folder.exists(), "Choose a fresh folder")
        plan = schedule("switch", 42)
        out = trial_dir(folder, 1, plan[0])
        with lab.exclusive(), keep_awake():
            execute_batch(folder, plan, [], before_cleanup=lambda: query_model(out, org))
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
    if "model" in data:
        model = data["model"]
        print(model["org"], "双节点查回的模型与账本一致，前一版和当前版在工作进程中的请求序号为",
              *(r["seq"] for r in model["versions"]))
    print("在演示页的“实链短测”中导入", dest)


if __name__ == "__main__":
    main()
