"""Offline checks for the local experiment. No Fabric or Caliper dependency."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from .metrics import Row, business_ledger, join, measure, replay, summarize
from .verify import classify, group_trials


class MeasurementTests(unittest.TestCase):
    def test_warmup_removed_and_both_directions_retained(self):
        row = dict(mode="fixed", target=300, send_s=60)
        second = dict(row, trial=2)
        cells = group_trials([dict(row, send_s=30), row, second])
        self.assertEqual(cells, {("fixed", 300): [row, second]})

    def test_screen_requires_backlog_or_reliable_delay_evidence(self):
        fast = dict(ratio=.95, coverage=1., all_delay=1., backlog=False)
        self.assertEqual(classify(fast, None), "tracking")
        slow = dict(fast, ratio=.94, all_delay=1.2)
        self.assertEqual(classify(slow, [fast]), "candidate")
        self.assertEqual(classify(slow, [fast, slow]), "inconclusive")
        empty = dict(slow, coverage=0., all_delay=None)
        self.assertEqual(classify(empty, [fast]), "inconclusive")
        self.assertEqual(classify(dict(empty, backlog=True), [fast]), "candidate")

    def test_invalid_and_tail_count_in_whole_tps(self):
        rows = [Row(0, 200, 100, 7, 0, "VALID"),
                Row(900, 1300, 1250, 8, 11, "MVCC_READ_CONFLICT"),
                Row(1000, 2010, 2000, 9, 0, "TIMEOUT")]
        result = summarize(rows, 1, 2)
        self.assertEqual(result["actual"], 2)
        self.assertEqual(result["tail"], 1)
        self.assertEqual(result["total"], 1.5)
        self.assertEqual(result["ratio"], .75)
        self.assertEqual(result["coverage"], 2/3)
        self.assertEqual(result["drain_s"], 1)
        self.assertEqual(result["all_delay"], .3)
        self.assertEqual(result["valid"], 1)
        self.assertEqual(result["mvcc"], 1/3)

    def test_pre_order_failure_is_not_a_commit_or_confirmation(self):
        rows = [Row(0, 10, None, None, None, "REJECTED"),
                Row(5, None, 2000, 7, 0, "MISSING")]
        report = summarize(rows, 1, 2)
        self.assertEqual(report["total"], .5)
        self.assertEqual(report["uncommitted"], 1)
        self.assertEqual(report["unresolved"], 0)
        self.assertIsNone(report["all_delay"])
        self.assertEqual(report["coverage"], 0)
        rows[0] = rows[0]._replace(status="TIMEOUT")
        self.assertIsNone(summarize(rows, 1, 2)["total"])

    def test_mismatch_rejected(self):
        with self.assertRaises(ValueError):
            summarize([Row(0, 20, 20, 7, 11, "VALID")], 1, 1)

    def test_full_audit_replay(self):
        with tempfile.TemporaryDirectory() as root:
            out = Path(root)
            txs = {}
            for worker in range(10):
                key = "identifier-" + str(worker)
                txs[key] = dict(org="org1", hash=str(worker), height=7, commit=2100, code=0)
                (out / f"start-{worker}.txt").write_text(str(100 + worker))
                records = [[key, 150 + worker, "org1", worker], [key, 2120, "VALID", "", 0, 0]]
                (out / f"tx-{worker}.jsonl").write_text("".join(json.dumps(r)+"\n" for r in records))
            with patch.dict(sys.modules, audit=SimpleNamespace()), \
                    patch(__package__ + ".metrics.business_ledger", return_value=txs):
                result = measure(out, 1, 10)
            self.assertEqual(replay(out / "rows.csv.gz", 1, 10), result)
            self.assertEqual(result["total"], 5)
            self.assertEqual(result["pending"], 10)
            with (out / "tx-0.jsonl").open("a") as f:
                f.write(json.dumps(records[0])+"\n")
            with self.assertRaises(ValueError):
                join(out, txs)

    def test_retries_require_a_prior_record_and_a_duplicate_validation_code(self):
        with tempfile.TemporaryDirectory() as root:
            out = Path(root)
            (out / "peer.log").write_text("[mychannel] Committed block [7] with 1\n"
                                           "[mychannel] Committed block [8] with 1\n")
            tx = dict(txid="x", org="org1", hash="abc", code=11, height=7, index=0)
            retry = dict(tx, height=8, code=9)
            tables = {"start.json": {"height": 7}, "end.json": {"height": 9},
                      "events.json": [], "observed.jsonl": [[7, 100], [8, 200]],
                      "blocks.jsonl": [tx, retry]}
            audit = SimpleNamespace(read=lambda p: tables[p.name], records=lambda p: tables[p.name])
            unique = business_ledger(out, audit)
            self.assertEqual(len(unique), 1)
            self.assertEqual(unique["x"]["commit"], 100)
            self.assertEqual(json.loads((out / "retries.json").read_text()), {"8": 1})
            retry["code"] = 11
            with self.assertRaises(ValueError):
                business_ledger(out, audit)
