"""Offline checks for the local experiment. No Fabric or Caliper dependency."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from .metrics import Row, join, measure, replay, summarize


class MeasurementTests(unittest.TestCase):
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
            fake = SimpleNamespace(ledger=lambda *args: (txs, [], {}))
            with patch.dict(sys.modules, audit=fake):
                result = measure(out, 1, 10)
            self.assertEqual(replay(out / "rows.csv.gz", 1, 10), result)
            self.assertEqual(result["total"], 5)
            self.assertEqual(result["pending"], 10)
            with (out / "tx-0.jsonl").open("a") as f:
                f.write(json.dumps(records[0])+"\n")
            with self.assertRaises(ValueError):
                join(out, txs)
