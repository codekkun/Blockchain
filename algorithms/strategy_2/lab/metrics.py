"""Join SDK events with individually audited Fabric transactions, then strip IDs.

The origin is the earliest Caliper worker start. Times in the published rows are
relative milliseconds. The SDK receipt clock and the Org1 observation clock are
distinct events on the same Linux monotonic timebase. See KUN analysis/search_metrics.py.
"""
import csv
import gzip
import io
import json
from pathlib import Path
from statistics import mean
from typing import NamedTuple


class Row(NamedTuple):
    sent_ms: int
    end_ms: int | None
    commit_ms: int | None
    block: int | None
    code: int | None
    status: str


NO_CONFIRMATION = {"ERROR", "TIMEOUT", "MISSING", "REJECTED"}
PRE_ORDER_ERRORS = ("No endorsement plan available", "No valid responses from any peers",
                    "DiscoveryService: fedchain error:",
                    "Peer endorsements do not match")
KNOWN_CODES = {0: "VALID", 10: "ENDORSEMENT_POLICY_FAILURE", 11: "MVCC_READ_CONFLICT",
               12: "PHANTOM_READ_CONFLICT"}


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def join(out, ledger):
    """Match each submitted ID once. ledger already excludes configuration blocks."""
    starts = {p.stem[6:]: int(p.read_text()) for p in out.glob("start-*.txt")}
    workers = {p.stem[3:]: p for p in out.glob("tx-*.jsonl")}
    _require(len(starts) == 10 and starts.keys() == workers.keys(), "Missing worker")
    origin = min(starts.values())
    sent, done = {}, {}
    for path in workers.values():
        with path.open(encoding="utf8") as f:
            for line in f:
                item = json.loads(line)
                _require(len(item) in (4, 6), "Invalid SDK event")
                tx = item[0]
                target = sent if len(item) == 4 else done
                _require(tx and tx not in target, "Empty or duplicate SDK transaction ID")
                target[tx] = item[1:]
    _require(sent and done.keys() <= sent.keys(), "No sends or orphan SDK return")
    _require(ledger.keys() <= sent.keys(), "Unrelated business transaction")
    rows = []
    for tx, (start, org, key) in sent.items():
        end, status, message, *_ = done.get(tx, (None, "MISSING", ""))
        if status == "ERROR" and any(marker in message for marker in PRE_ORDER_ERRORS):
            status = "REJECTED"
        commit = height = code = None
        if tx in ledger:
            item = ledger[tx]
            _require((org, str(key)) == (item["org"], item["hash"]), "Argument mismatch")
            commit, height, code = item["commit"] - origin, item["height"], item["code"]
        rows.append(Row(start - origin, None if end is None else end - origin,
                        commit, height, code, status))
    return sorted(rows, key=lambda r: r.sent_ms)


def _mean_delay(rows):
    return mean(r.end_ms - r.sent_ms for r in rows) / 1000 if rows else None


def summarize(rows, seconds, target):
    """Include all business commits, even late or invalid. Never substitute a timeout."""
    _require(seconds > 0 and target > 0, "Invalid load")
    stop = seconds * 1000
    events, commits, receipts = [], [], []
    for r in rows:
        _require(r.sent_ms >= 0 and (r.end_ms is None or r.end_ms >= r.sent_ms),
                 "Non-causal SDK timestamps")
        _require((r.status == "MISSING") == (r.end_ms is None), "Missing return data")
        events.append((r.sent_ms, 1))
        if r.end_ms is not None:
            events.append((r.end_ms, -1))
        if r.commit_ms is not None:
            _require(r.status != "REJECTED", "Pre-order rejection found in a block")
            _require(r.block is not None and r.code is not None and r.commit_ms >= r.sent_ms,
                     "Invalid ledger record")
            commits.append(r)
        else:
            _require(r.block is None and r.code is None, "Partial ledger record")
        if r.status not in NO_CONFIRMATION:
            _require(r.code is not None and KNOWN_CODES.get(r.code) == r.status,
                     "SDK confirmation and ledger code disagree")
            receipts.append(r)
    _require(commits, "No business commits")
    final = max(r.commit_ms for r in commits)
    _require(final > 0, "Invalid elapsed time")
    last = max(r.sent_ms for r in rows)
    sent_in = sum(r.sent_ms < stop for r in rows)
    actual = sent_in / seconds
    # Only an explicit pre-order rejection can explain a missing ledger ID.
    # A client timeout or generic error alone cannot do that.
    rejected = sum(r.status == "REJECTED" for r in rows)
    uncommitted = len(rows) - len(commits)
    unresolved = uncommitted - rejected
    total = len(commits) * 1000 / final if not unresolved else None
    current = peak = 0
    for _, delta in sorted(events):
        current += delta
        peak = max(peak, current)

    def pending(t):
        return sum(r.sent_ms < t and (r.end_ms is None or r.end_ms >= t) for r in rows)

    series = [pending(t) for t in range(10000, int(stop) + 1, 10000)]
    # The KUN 60 s screen ignores the first 10 s. Retain all three points on a 30 s trial.
    p = series[1:] if seconds == 60 else series
    steady_receipts = [r for r in receipts if 10000 <= r.end_ms < stop]
    return dict(
        target=target, send_s=seconds, sent_all=len(rows), sent_in=sent_in, tail=len(rows)-sent_in,
        actual=actual, input_ok=abs(actual-target) <= target * .05, committed=len(commits),
        seconds=final/1000, total=total, ratio=total/actual if actual and total else None,
        drain_s=max(0, final-stop)/1000, after_last_send_s=max(0, final-last)/1000,
        last_send_ms=last, last_commit_ms=final, early_ms=max(0, stop-final),
        all_delay=_mean_delay(receipts), all_confirmed=len(receipts), coverage=len(receipts)/len(rows),
        delay=_mean_delay(steady_receipts), confirmed=len(steady_receipts),
        timeout=sum(r.status == "TIMEOUT" for r in rows), errors=sum(r.status == "ERROR" for r in rows),
        missing_receipts=len(rows)-len(receipts), uncommitted=uncommitted, unresolved=unresolved,
        rejected=rejected,
        pending=pending(stop), peak=peak, pending_series="/".join(map(str, series)),
        backlog=any(a < b < c <= p[-1] for a, b, c in zip(p, p[1:], p[2:])),
        valid=sum(r.code == 0 for r in commits) * 1000 / final if total else None,
        mvcc=sum(r.code == 11 for r in commits)/len(commits),
        endorsement=sum(r.code == 10 for r in commits), blocks=len({r.block for r in commits}))


def replay(path, seconds, target):
    """Reproduce metrics without the SDK, network or identifiable transaction logs."""
    with gzip.open(path, "rt", encoding="ascii", newline="") as f:
        data = csv.reader(f)
        _require(tuple(next(data)) == Row._fields, "Unknown record format")
        rows = [Row(*(int(v) if v else None for v in row[:-1]), row[-1]) for row in data]
    return summarize(rows, seconds, target)


def measure(out, seconds, target):
    """Call the pinned native harness's height, config, TxID and block-count checks."""
    import audit
    out = Path(out)
    transactions, _, _ = audit.ledger(out, {"count": 10})
    rows = join(out, transactions)
    metrics = summarize(rows, seconds, target)
    path = out / "rows.csv.gz"
    with path.open("wb") as raw, gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as gz, \
            io.TextIOWrapper(gz, encoding="ascii", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(Row._fields)
        writer.writerows(rows)
    _require(metrics == replay(path, seconds, target), "Replay failed")
    (out / "metrics.json").write_text(json.dumps(metrics, indent=2) + "\n", encoding="utf8")
    return metrics
