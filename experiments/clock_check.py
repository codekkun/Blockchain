"""Compare adjacent Peer UTC log stamps with the native monotonic receipt clock.

An independent diagnostic only. It never changes the cohort or acceptance rule.
Use --export ROOT_OF_RUNS after the report, or verify the public tables by default.
"""
import argparse
from datetime import datetime, timezone
from pathlib import Path
import re

from audit import read, records, require
from compare_study import PUBLISHED, table
from run import write_csv

STAMP = re.compile(r"(\d+-\d+-\d+ \d+:\d+:\d+\.\d+) UTC .*?\[mychannel\] Committed block \[(\d+)\]")


def compare(out, start, end):
    wall = {}
    with (out / "peer.log").open(encoding="utf8") as log:
        for line in log:
            m = STAMP.search(line)
            if m and start <= int(m[2]) < end:
                block = int(m[2])
                require(block not in wall, "Repeated wall timestamp")
                instant = datetime.fromisoformat(m[1]).replace(tzinfo=timezone.utc)
                wall[block] = round(instant.timestamp()*1000)
    observed = list(records(out/"observed.jsonl"))
    require(end-start >= 2 and sorted(wall) == [h for h, _ in observed] == list(range(start,end)),
            "Missing clock observations")
    steps = [(wall[h]-wall[h-1], h, after-before)
             for (_, before), (h, after) in zip(observed, observed[1:])]
    delta, block, gap = min(steps)
    least = min(s[2] for s in steps)
    require(least >= 0, "Non-monotone receipt clock")
    return dict(intervals=len(steps), utcReversals=sum(s[0] < 0 for s in steps),
                minUtcStepMs=delta, block=block, sameReceiptStepMs=gap, minReceiptStepMs=least)


def audit_clocks(directory, raw=None):
    heights = table(directory, "heights")
    source = read(directory/"environment.json")["batches"]
    require(heights and set(source) == {r["batch"] for r in heights} and
            len(heights) == sum(len(r["plan"]) for r in source.values()), "Incomplete clock study")
    if raw is not None:
        rows = []
        for h in heights:
            key = {k:h[k] for k in ("batch","label")}
            out = (raw/key["batch"]/key["label"]).resolve()
            require(out.is_relative_to(raw.resolve()), "Unexpected source location")
            require(source[key["batch"]]["backend"] == "native", "Needs native timestamps")
            rows.append(dict(key, **compare(out, int(h["startHeight"]), int(h["endHeight"]))))
        write_csv(directory/"clocks.csv", rows)
    # The public extract checks coverage and consistency. Original UTC values stay private.
    rows = table(directory, "clocks")
    require(len(rows) == len(heights), "Missing clock diagnostics")
    for row, h in zip(rows, heights):
        require(all(row[k] == h[k] for k in ("batch","label")), "Wrong clock sample")
        n, rev, step, block, gap, least = (int(row[k]) for k in (
            "intervals", "utcReversals", "minUtcStepMs", "block", "sameReceiptStepMs", "minReceiptStepMs"))
        start, end = int(h["startHeight"]), int(h["endHeight"])
        require(start < block < end and n == end-start-1 and 0 <= rev <= n and
                (step < 0) == (rev > 0) and 0 <= least <= gap, "Inconsistent clock diagnostic")
    print(len(rows), "trials,", sum(int(r["utcReversals"]) > 0 for r in rows),
          "with UTC reversals, minimum UTC step", min(int(r["minUtcStepMs"]) for r in rows),
          "ms, minimum receipt step", min(int(r["minReceiptStepMs"]) for r in rows), "ms")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, nargs="?", default=PUBLISHED)
    parser.add_argument("--export", type=Path, metavar="RAW_ROOT")
    args = parser.parse_args()
    audit_clocks(args.directory, args.export)
