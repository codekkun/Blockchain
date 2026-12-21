"""Recompute reserve-01 statistics and check the public evidence without a running chain."""

from collections import defaultdict
import csv
from itertools import product
import json
import re
from pathlib import Path
from statistics import mean, median
import argparse

from audit import require
from feedback import ALL_ONLINE, Controller, MAX_GAP_MS
from run import ROOT, write_csv
from study import POLICIES, REPS, TRACES, plan_for

PUBLISHED = ROOT / "docs/results/reserve-01"


def table(directory, name):
    with (directory / (name + ".csv")).open(encoding="utf8", newline="") as f:
        return list(csv.DictReader(f))


def key(row):
    return row["scenario"], int(row["rep"]), row["policy"]


def sign_flip(differences):
    """Two-sided, exact enumeration using integer deadline counts, ties included."""
    require(0 < len(differences) <= 12, "Invalid number of paired repetitions")
    observed = abs(sum(differences))
    exceed = sum(abs(sum(a*b for a, b in zip(signs, differences))) >= observed
                 for signs in product([-1, 1], repeat=len(differences)))
    return exceed / (2 ** len(differences))


def paired_differences(pairs, seconds):
    values = [a - b for a, b in pairs]
    require(values and seconds > 0, "Expected paired data")
    return dict(reps=len(values), meanDeltaTPS=round(mean(values)/seconds, 5),
                medianDeltaTPS=round(median(values)/seconds, 5),
                minDeltaTPS=round(min(values)/seconds, 5), maxDeltaTPS=round(max(values)/seconds, 5),
                wins=sum(x > 0 for x in values), draws=values.count(0), losses=sum(x < 0 for x in values),
                countDifferences=" ".join(map(str, values)), signFlipP=sign_flip(values))


def recommend(trials, deadline=1000, budget=400):
    """Require the latency budget in five of six complete repetitions."""
    require(deadline in (500, 1000, 2000) and budget >= 0, "Invalid constraints")
    choices = []
    for p in POLICIES:
        arm = [r for r in trials if r["policy"] == p]
        require(len(arm) == len(REPS) and {int(r["rep"]) for r in arm} == set(REPS),
                "Incomplete repetitions")
        score = sum(int(r[f"valid{deadline}"]) for r in arm)
        passes = sum(r["lowP95Ms"] not in ("", None) and float(r["lowP95Ms"]) <= budget for r in arm)
        choices.append(dict(policy=p, deadlineMs=deadline, budgetMs=budget, passes=passes,
                            eligible=passes >= 5, deadlineCount=score,
                            tps=round(score/(90*len(arm)), 5)))
    choices.sort(key=lambda r: (-r["deadlineCount"], r["policy"]))
    best = max((r["deadlineCount"] for r in choices if r["eligible"]), default=None)
    return [dict(row, selected=row["eligible"] and row["deadlineCount"] == best) for row in choices]


def replay_control(policy, ticks, events):
    """Independently replay all aggregate inputs, including skipped and busy ticks."""
    if policy not in ALL_ONLINE:
        require(not ticks and not events, "Fixed policy with control events")
        return
    controller = Controller(policy, -10000)
    previous, last_valid, pending, index = -10000, None, None, 0
    for row in ticks:
        tick, busy = int(row["tickMs"]), int(row["busy"])
        require(tick-previous >= 500 and tick < 90000 and busy in (0, 1), "Bad control clock")
        previous = tick
        if pending is not None and not busy:
            require(int(pending["returnedMs"]) <= tick, "Pending switch")
            controller.current = int(pending["count"])
            pending = None
        require(busy == int(pending is not None), "Wrong pending state")
        if not row["rate"]:
            require(row["change"] == "0" and not any(row[k] for k in ("current", "target", "queued")),
                    "Unexpected input at a skipped tick")
            controller.missing()
            continue
        require(tick <= (-5500 if last_valid is None else last_valid + MAX_GAP_MS), "Coverage gap")
        last_valid = tick
        action = controller.observe(tick, float(row["rate"]), int(row["queued"]), bool(busy))
        require(all(int(row[k]) == action[k] for k in ("current", "target", "change")), "Policy replay differs")
        if action["change"]:
            require(index < len(events), "Lost switch")
            pending = events[index]
            require(int(pending["decisionMs"]) == tick and int(pending["count"]) == action["target"],
                    "Decision missing from configuration log")
            index += 1
    require(last_valid is not None and 90000 - last_valid <= MAX_GAP_MS and index == len(events),
            "Missing controller tail")


def indexed_series(directory, name):
    rows = defaultdict(list)
    for row in table(directory, name):
        rows[key(row)].append(row)
    return rows


def check_summaries(directory, trials):
    """Rebuild all published group statistics and paired deltas from rounded trial rows."""
    from analyze_dynamic import STATS, summaries
    fields = {*STATS, "rep", "seed", "n", "mvcc", "other", "unknown", "timeouts", "valid1000"}
    numeric = []
    for r in trials:
        row = dict(r)
        for k in fields:
            row[k] = (float(r[k]) if "." in r[k] or "e" in r[k].lower() else int(r[k])) if r[k] else None
        numeric.append(row)
    for name, expected in zip(("groups", "pairs"), summaries(numeric, "Grace-30")):
        actual = table(directory, name)
        require(len(actual) == len(expected), f"Incomplete {name}")
        for a, b in zip(actual, expected):
            require(a.keys() == b.keys(), f"Unexpected {name} columns")
            for k, v in b.items():
                if isinstance(v, float):
                    # Each published operand and the result were independently rounded to 5 decimals.
                    require(abs(float(a[k])-v) < 0.000016, f"Invalid {name} statistic {k}")
                else:
                    require(a[k] == ("" if v is None else str(v)), f"Invalid {name} field {k}")


def check_spans(plan, trial, bins, segments, phases, peaks):
    """Reject duplicate windows and recalculate the deviation flag from actual sends."""
    expected_peaks = []
    cursor, errors = 0, []
    require(len(segments) == len(plan["stages"]) - 1, "Segment count differs")
    for i, ((seconds, rate), row) in enumerate(zip(plan["stages"][1:], segments), 1):
        stop = cursor + seconds
        require((int(row["segment"]), int(row["rate"]), float(row["startSec"]), float(row["endSec"]))
                == (i, rate, cursor, stop), "Segment boundaries differ")
        sent = sum(int(b["sent"]) for b in bins[cursor:stop])
        error = 100 * abs(sent / seconds / rate - 1)
        require(sent == int(row["sent"]) and round(error, 5) == float(row["sendErrorPct"]), "Send error differs")
        errors.append(error)
        if rate == 250:
            expected_peaks.extend((i, p, p-cursor) for p in range(cursor, stop, 5))
        cursor = stop
    require(round(max(errors), 5) == float(trial["maxPhaseSendErrorPct"]), "Send deviation differs")
    require([(int(b["segment"]), float(b["startSec"]), float(b["onsetSec"])) for b in peaks]
            == expected_peaks, "Incomplete peaks")
    for b in peaks:
        second = int(float(b["startSec"]))
        period = bins[second:second+5]
        require(sum(int(r["ok1000"]) for r in period) == int(b["valid1000"]), "Peak totals differ")
    require([int(r["rate"]) for r in phases] == [100, 250], "Phase count differs")
    for part, row in zip(("low", "high"), phases):
        require(trial[part+"P95Ms"] == row["p95Ms"], "Phase latency differs")
        require(round(int(row["valid1000"]) / float(row["seconds"]), 5) == float(trial[part+"Good1000TPS"]),
                "Phase count differs")


def verify(directory):
    """Cross-check counts at different resolutions, controller targets and ledger evidence."""
    trials = table(directory, "trials")
    root = json.loads((directory / "environment.json").read_text(encoding="utf8"))
    plans = {}
    reference = None
    for batch, info in root["batches"].items():
        require(info["dirty"] is False, "Unversioned measurement code")
        require(re.fullmatch(r"[A-Za-z0-9_-]+", batch) and re.fullmatch(r"[a-f0-9]{40}", info["git"]),
                "Invalid batch or revision")
        common = {k:info.get(k) for k in ("git", "node", "fabric", "backend", "binaries", "clock", "sha256")}
        require(reference is None or reference == common, "Mixed measurement builds")
        reference = common
        plan = info["plan"]
        require(plan == plan_for(plan[0]["scenario"], plan[0]["rep"], root["seed"]), "Invalid plan")
        for i, item in enumerate(plan, 1):
            require(key(item) not in plans, "Repeated trial")
            plans[key(item)] = (batch, f"{i:02d}-{item['scenario']}-{item['policy']}", item)
    indexed = {key(r): r for r in trials}
    require(len(indexed) == len(trials) and set(plans) == set(indexed) ==
            set(product(TRACES, REPS, POLICIES)), "Study incomplete")
    check_summaries(directory, trials)
    boundaries = table(directory, "heights")
    heights = {(r["batch"], r["label"]): r for r in boundaries}
    require(len(boundaries) == len(heights) == len(trials), "Missing ledger boundaries")
    obs, switches, ticks, phases, parts, peaks = (
        indexed_series(directory, n) for n in ("seconds", "changes", "controller", "phases", "segments", "high_intervals"))
    triggers = table(directory, "decisions")
    decisions = {(key(r), int(r["decisionMs"])): r for r in triggers}
    require(len(decisions) == len(triggers), "Duplicate trigger")
    require(all(set(series) == set(indexed) for series in (obs, phases, parts, peaks)) and
            set(switches) <= set(indexed) and set(ticks) <= set(indexed), "Unknown time series")
    previous = {}
    for identity, trial in sorted(indexed.items(), key=lambda t: (t[1]["batch"], t[1]["label"])):
        batch, label, plan = plans[identity]
        require((trial["batch"], trial["label"]) == (batch, label), "Trial order changed")
        require(all(str(plan[k]) == trial[k] for k in ("seed", "mode", "timeout", "count")), "Plan mismatch")
        require(int(trial["n"]) == sum(int(trial[k]) for k in ("valid", "mvcc", "notInBlock")) == 14500
                and int(trial["unknown"]) == int(trial["other"]) == 0, "Unresolved transactions")
        h = heights[batch, label]
        require(h["count"] == trial["count"] and h["timeout"] == trial["timeout"], "Wrong block parameters")
        require(int(h["endHeight"])-int(h["startHeight"]) == int(trial["blocks"])+int(trial["switches"])
                and h["stale"] == trial["mvcc"], "Read/write version count differs")
        if batch in previous:
            height, block_hash, count, timeout = previous[batch]
            changed = (count, timeout) != (int(trial["count"]), trial["timeout"])
            require(int(h["startHeight"]) == height + int(changed), "Ledger gap")
            require(block_hash == h["previousBlockHash" if changed else "startBlockHash"], "Ledger hash differs")
        current = int(trial["count"])
        events = switches[identity]
        require(len(events) == int(trial["switches"]), "Switch count differs")
        replay_control(trial["policy"], ticks[identity], events)
        control = {int(r["tickMs"]): r for r in ticks[identity]}
        prior = None
        for e in events:
            stamp, target = int(e["decisionMs"]), int(e["count"])
            require(prior is None or stamp-prior >= 5000, "Invalid switch spacing")
            d = decisions.pop((identity, stamp))
            require(round(float(control[stamp]["rate"]), 3) == float(d["rate"]) and
                    control[stamp]["queued"] == d["queued"], "Trigger measurement differs")
            require(int(d["current"]) == current and int(d["target"]) == target and
                    stamp <= int(e["commandMs"]) <= int(e["effectiveMs"]) <= int(e["returnedMs"])+1000
                    and int(e["effectiveMs"])-stamp == int(e["lagMs"]), "Unmatched decision")
            current, prior = target, stamp
        previous[batch] = (int(h["endHeight"]), h["endBlockHash"], current, trial["timeout"])
        bins = obs[identity]
        require([int(b["second"]) for b in bins] == list(range(90)), "Incomplete issue windows")
        check_spans(plan, trial, bins, parts[identity], phases[identity], peaks[identity])
        for b in bins:
            require(int(b["sent"]) == int(b["valid"])+int(b["mvcc"])+int(b["missing"]) and
                    0 <= int(b["ok500"]) <= int(b["ok1000"]) <= int(b["ok2000"]) <= int(b["valid"]),
                    "Invalid issue window")
        for measure, field in (("sent", "sent"), ("valid", "issuedValid"), ("mvcc", "issuedMVCC"),
                               ("missing", "issuedNotInBlock"), ("ok500", "valid500"), ("ok1000", "valid1000"),
                               ("ok2000", "valid2000")):
            require(sum(int(b[measure]) for b in bins) == int(trial[field]), "Issue totals differ")
        for ms in (500, 1000, 2000):
            require(round(int(trial[f"valid{ms}"])/90, 5) == float(trial[f"good{ms}TPS"]), "TPS differs")
    sampled = set()
    require(not decisions, "Extra controller decisions")
    for case in json.loads((directory / "cases.json").read_text(encoding="utf8")):
        r = indexed[key(case)]
        require((r["batch"], r["label"]) == (case["batch"], case["label"]), "Wrong example")
        identity = case["scenario"], case["policy"]
        require(identity not in sampled and re.fullmatch(r"org[0-9]{1,2}", case["org"]) and
                3 <= len(case["transactions"]) <= 6 and case["transactions"][2]["code"] == 11,
                "Unexpected conflict example")
        sampled.add(identity)
        prior = None
        for tx in case["transactions"]:
            require(re.fullmatch(r"[0-9a-f]{64}", tx["txid"]) and tx["sentMs"] <= tx["commitMs"],
                    "Invalid example metadata")
            require(prior is None or prior == tx["before"], "Example chain broken")
            valid = tx["before"] == tx["read"]
            require(tx["code"] == (0 if valid else 11) and tx["read"] <= tx["before"] < tx["position"]
                    and tx["after"] == (tx["position"] if valid else tx["before"]), "Example replay differs")
            prior = tx["after"]
    return trials


def compute(directory):
    rows = verify(directory)
    trials = {key(r): r for r in rows}
    peak_counts = defaultdict(int)
    onset = []
    for b in table(directory, "high_intervals"):
        if float(b["onsetSec"]) != 0:
            continue
        kind = "first" if int(b["segment"]) == 2 else "later"
        peak_counts[key(b), kind] += int(b["valid1000"])
    comparisons, choices = [], []
    for scenario in TRACES:
        scene = [r for r in rows if r["scenario"] == scenario]
        flagged = sorted({int(r["rep"]) for r in scene if float(r["maxPhaseSendErrorPct"]) > 5})
        for deadline in (500, 1000, 2000):
            choices.extend(dict(scenario=scenario, **choice) for choice in recommend(scene, deadline))
        for p in POLICIES:
            if p == "Grace-30":
                continue
            for sel in ("all", "onTarget") if flagged else ("all",):
                reps = [r for r in REPS if sel == "all" or r not in flagged]
                if not reps:
                    continue
                a = [(scenario, r, "Grace-30") for r in reps]
                b = [(scenario, r, p) for r in reps]
                pairs = [(int(trials[i]["valid1000"]), int(trials[j]["valid1000"])) for i, j in zip(a, b)]
                identity = dict(scenario=scenario, target="Grace-30", base=p, subset=sel,
                                flaggedReps=" ".join(map(str, flagged)))
                comparisons.append(dict(identity, **paired_differences(pairs, 90)))
                for kind, seconds in (("first", 5), ("later", 10)):
                    if scenario == "plateau" and kind == "later":
                        continue
                    window = [(peak_counts[i, kind], peak_counts[j, kind]) for i, j in zip(a, b)]
                    onset.append(dict(identity, peaks=kind, **paired_differences(window, seconds)))
    return dict(comparisons=comparisons, onset=onset, choices=choices,
                boundary=stop_sensitivity(directory, rows), budgets=budget_sensitivity(rows),
                accounting=accounting(directory, rows), starts=peak_starts(directory, rows))


def accounting(directory, rows):
    """Separate all attempts from the issue cohort. Include denominators for the P95 filter."""
    changes = indexed_series(directory, "changes")
    low = {key(r):r for r in table(directory, "phases") if int(r["rate"]) == 100}
    output = []
    for s, p in product(TRACES, POLICIES):
        arm = [r for r in rows if (r["scenario"], r["policy"]) == (s, p)]
        lags = [int(e["lagMs"]) for r in arm for e in changes[key(r)]]
        delays = sorted(int(r["lowP95Ms"]) for r in arm if r["lowP95Ms"])
        result = dict(scenario=s, policy=p, repetitions=len(arm))
        for field in ("n", "valid", "mvcc", "notInBlock", "sent", "issuedValid", "issuedMVCC",
                      "issuedNotInBlock", "valid500", "valid1000", "valid2000", "switches"):
            result[field] = sum(int(r[field]) for r in arm)
        result.update(late1000=result["issuedValid"]-result["valid1000"],
                      lowSent=sum(int(low[key(r)]["sent"]) for r in arm),
                      lowSuccess=sum(int(low[key(r)]["successful"]) for r in arm),
                      minBudgetMs=delays[4] if len(delays) >= 5 else "",
                      lagMedianMs=median(lags) if lags else "", lagMaxMs=max(lags, default=""))
        require(result["switches"] == len(lags) and result["lowSuccess"] <= result["lowSent"] and
                result["sent"] == sum(result[k] for k in
                                      ("valid1000", "late1000", "issuedMVCC", "issuedNotInBlock")),
                "Incomplete outcome accounting")
        output.append(result)
    return output


def peak_starts(directory, rows):
    """Capacity in effect exactly at the scheduled onset, not at first successful submission."""
    changes = indexed_series(directory, "changes")
    peaks = indexed_series(directory, "high_intervals")
    output = []
    for r in rows:
        identity = key(r)
        for order, b in enumerate((b for b in peaks[identity] if float(b["onsetSec"]) == 0), 1):
            start = int(float(b["startSec"])*1000)
            events = [e for e in changes[identity] if int(e["effectiveMs"]) <= start]
            count = int(events[-1]["count"] if events else r["count"])
            n, valid, timely, conflict, missing = (int(b[k]) for k in
                ("sent", "issuedValid", "valid1000", "issuedMVCC", "issuedNotInBlock"))
            require(n == valid + conflict + missing and valid >= timely, "Unexpected onset losses")
            output.append(dict(scenario=identity[0], rep=identity[1], policy=identity[2], peak=order,
                               startMs=start, capacity=count, sent=n, valid1000=timely, late=valid-timely,
                               mvcc=conflict, missing=missing))
    return output


def stop_sensitivity(directory, rows):
    """Exploratory check prompted by the first replicate. Keep the primary window unchanged."""
    bins = indexed_series(directory, "seconds")
    output = []
    for r in rows:
        series = bins[key(r)]
        before = sum(int(b["ok1000"]) for b in series[:-1])
        last = series[-1]
        output.append(dict(scenario=r["scenario"], rep=int(r["rep"]), policy=r["policy"],
                           first89OK=before, first89TPS=round(before/89, 5), lastSecSent=int(last["sent"]),
                           lastSecOK=int(last["ok1000"]), lastSecLate=int(last["valid"])-int(last["ok1000"]),
                           all90OK=int(r["valid1000"]), all90TPS=float(r["good1000TPS"])))
    return output


def budget_sensitivity(rows):
    """Exact breakpoints for 5-of-6 eligibility at any non-negative latency budget."""
    output = []
    for scenario in TRACES:
        scene = [r for r in rows if r["scenario"] == scenario]
        thresholds = {0}
        for policy in POLICIES:
            latencies = sorted(int(r["lowP95Ms"]) for r in scene if r["policy"] == policy and r["lowP95Ms"])
            if len(latencies) >= 5:
                thresholds.add(latencies[4])
        for deadline in (500, 1000, 2000):
            for budget in sorted(thresholds):
                choices = recommend(scene, deadline, budget)
                output.append(dict(scenario=scenario, deadlineMs=deadline, fromBudgetMs=budget,
                                   eligible=" ".join(r["policy"] for r in choices if r["eligible"]),
                                   selected=" ".join(r["policy"] for r in choices if r["selected"])))
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, nargs="?", default=PUBLISHED)
    parser.add_argument("--check", action="store_true", help="verify generated comparisons without writing")
    args = parser.parse_args()
    output = compute(args.directory)
    for name, rows in output.items():
        if args.check:
            require(table(args.directory, name) == [{k: str(v) for k, v in row.items()} for row in rows],
                    f"Published {name} differs")
        else:
            write_csv(args.directory / (name+".csv"), rows)
    for entry in output["comparisons"]:
        if entry["base"] == "V1":
            print(entry["scenario"], entry["subset"], entry["meanDeltaTPS"], "TPS",
                  entry["wins"], "/", entry["reps"], "p =", entry["signFlipP"])


if __name__ == "__main__":
    main()
