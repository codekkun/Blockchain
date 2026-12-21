"""Regression tests for the paired reserve experiment. No running network required."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "experiments"))
import audit
import dynamic_stats
import feedback
import lab
import native
import report
import run
import study


class ReserveExperiment(unittest.TestCase):
    def test_balanced_order_and_quota(self):
        for name in study.TRACES:
            plans = [study.plan_for(name, r) for r in study.REPS]
            order = [[t["policy"] for t in plan] for plan in plans]
            self.assertTrue(all(set(col) == set(study.POLICIES) for col in zip(*order)))
            pairs = Counter((a, b) for row in order for a, b in zip(row, row[1:]))
            self.assertEqual((len(pairs), set(pairs.values())), (30, {1}))
            self.assertEqual(len({p[0]["seed"] for p in plans}), 6)
            for plan in plans:
                self.assertEqual(len({t["seed"] for t in plan}), 1)
                for t in plan:
                    self.assertEqual(run.spec(t)["test"]["rounds"][0]["txNumber"], 14500)
                    self.assertEqual(sum(s for s, _ in t["stages"]), 100)
                    self.assertEqual(sum(s for s, r in t["stages"] if r == 250), 30)
                    self.assertEqual(t["timeout"] == "200ms", t["policy"] == "Fixed-50-200ms")
        for rep in study.REPS:
            a, b = (study.plan_for(name, rep) for name in ("waves", "stagger"))
            self.assertEqual([dict(t, scenario="stagger", stagger=True) for t in a], b)

    def test_staggering_changes_only_the_planned_time(self):
        trial = dict(mode="W3", stages=[[1, 10]], stagger=True, seed=9)
        rows = [dict(worker=i, seq=1, org=f"org{i * 10 + 1}", planned=1000 + i*100,
                     hash=hashlib.sha256(f"9/{i}/1".encode()).hexdigest()[:24]) for i in range(10)]
        audit.check_schedule(rows, trial, 1000)
        with self.assertRaisesRegex(ValueError, "Schedule mismatch"):
            audit.check_schedule(rows, dict(trial, stagger=False), 1000)

    def test_short_timeout_is_a_distinct_control(self):
        t = dict(policy="Fixed-50-200ms", count=50, timeout="200ms")
        feedback.verify(None, t, 0, 10000, [])
        for wrong in [dict(t, timeout="4s"), dict(t, policy="Fixed-50"), dict(t, count=10)]:
            with self.assertRaises(ValueError):
                feedback.verify(None, wrong, 0, 10000, [])

    def test_low_phase_does_not_expand_and_grace_expires(self):
        c = feedback.Controller("Grace-30", 0)
        self.assertEqual(c.observe(2500, 100, 15, False)["target"], 10)
        self.assertFalse(c.observe(4500, 250, 90, False)["change"])
        self.assertTrue(c.observe(5000, 250, 90, False)["change"])
        c.current = 50
        self.assertEqual(c.observe(5500, 100, 0, False)["target"], 30)
        c.current = 30
        self.assertEqual(c.observe(29999, 100, 0, False)["target"], 30)
        self.assertEqual(c.observe(30000, 100, 0, False)["target"], 10)
        self.assertTrue(c.observe(30500, 100, 0, False)["change"])
        self.assertEqual(feedback.target("V1", 30, 100, 0), 10)

    @unittest.skipUnless(sys.platform == "linux", "Native Linux only")
    def test_partial_batch_archive_preserves_both_network_and_evidence(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            local = root / ".native-lab"
            local.mkdir()
            runs = root / "runs"
            batch = runs / "demo-waves-r2"
            batch.mkdir(parents=True)
            plan = study.plan_for("waves", 2)
            run.save(batch / "plan.json", plan)
            (batch / "incomplete").write_text("raw")
            owner = local / "batch.json"
            run.save(owner, dict(native=True, folder=str(batch)))
            (local / "organizations").mkdir()
            (local / "organizations" / "placeholder").write_text("private")
            with patch.multiple(lab, LAB=local, OWNER=owner, ROOT=root, NATIVE_CONFIG="config"), \
                    patch.object(study, "RUNS", runs), patch.object(native, "preflight") as check:
                with lab.exclusive():
                    with self.assertRaisesRegex(ValueError, "Different study"):
                        study.archive_native(batch, study.plan_for("waves", 3))
                    with self.assertRaisesRegex(ValueError, "owner"):
                        study.archive_native(runs, plan)
                    (batch / "heights.csv").touch()
                    with self.assertRaisesRegex(ValueError, "verified"):
                        study.archive_native(batch, plan)
                    (batch / "heights.csv").unlink()
                    (local / "unexpected").touch()
                    with self.assertRaisesRegex(ValueError, "Unmanaged"):
                        study.archive_native(batch, plan)
                    (local / "unexpected").unlink()
                    check.side_effect = RuntimeError("busy port")
                    with self.assertRaisesRegex(RuntimeError, "busy port"):
                        study.archive_native(batch, plan)
                    check.side_effect = None
                    data, deployment = study.archive_native(batch, plan)
                self.assertEqual((data / "incomplete").read_text(), "raw")
                self.assertEqual((deployment / "deployment/organizations/placeholder").read_text(), "private")
                self.assertFalse(local.exists() or batch.exists())
                self.assertEqual(deployment.stat().st_mode & 0o077, 0)
                self.assertFalse(deployment.is_relative_to(runs))

    def test_unobserved_time_cannot_confirm_a_proposal(self):
        c = feedback.Controller("V1", 0)
        self.assertFalse(c.observe(4900, 250, 60, False)["change"])
        self.assertFalse(c.observe(40000, 250, 60, False)["change"])
        c.missing()
        self.assertFalse(c.observe(40500, 250, 60, False)["change"])
        self.assertTrue(c.observe(41000, 250, 60, False)["change"])

    def test_replay_rejects_truncated_and_gapped_observations(self):
        with TemporaryDirectory() as tmp:
            p = Path(tmp)
            for i in range(10):
                (p / f"samples-{i}.csv").write_text("".join(
                    f"{t*500},{t*5},{t*5}\n" for t in range(20)))
            live = feedback.Live(p, "V1", 0)
            trial = dict(policy="V1", count=10, timeout="4s")
            live.poll(2000, False)
            with self.assertRaisesRegex(ValueError, "tail"):
                feedback.verify(p, trial, 0, 195000, [])
            live.poll(5000, False)
            with self.assertRaisesRegex(ValueError, "coverage"):
                feedback.verify(p, trial, 0, 5500, [])

    def test_native_log_keeps_both_clocks(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            raw = "2026-12-21 08:00:00.000 UTC [mychannel] Committed block [7] with 1 transaction(s)\n"
            (folder / "org1.log").write_text(raw)
            (folder / "org1-commits.jsonl").write_text("[6,802]\n[7,808]\n")
            with patch.object(lab, "LAB", folder):
                native.commit_log(folder / "peer.log", 7, 8)
            self.assertEqual((folder / "peer.log").read_text(), raw)
            self.assertEqual(list(audit.records(folder / "observed.jsonl")), [[7, 808]])
            self.assertEqual(native.orderer_env()["ORDERER_GENERAL_LISTENADDRESS"], "127.0.0.1")
            for i in (1, 2):
                self.assertTrue(native.peer_env(i)["CORE_PEER_LISTENADDRESS"].startswith("127.0.0.1:"))

    def test_replay_before_cleanup(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "runs"
            local = root / ".lab"
            local.mkdir()
            rows = []
            for i in (1, 2):
                out = folder / f"t{i}"
                out.mkdir(parents=True)
                run.save(out / "trial.json", dict(count=10, timeout="4s"))
                run.save(out / "origin", 0)
                run.save(out / "start.json", dict(height=i, currentBlockHash=str(i)))
                run.save(out / "end.json", dict(height=i+1, currentBlockHash=str(i+1)))
                run.save(out / "switches.json", [])
                tx = dict(org="org1", height=i, index=0, readBlock=i-1, readIndex=0, code=0)
                (out / "blocks.jsonl").write_text(json.dumps(tx))
                rows.append(dict(label=out.name, blocks=1, switches=0, mvcc=0, versionedReads=1,
                                 policy="Fixed-30", scenario="waves", seed=42, rep=i))
            self.assertEqual(len(dynamic_stats.replay_batch(folder, rows)), 2)
            (out / "blocks.jsonl").write_text(json.dumps(dict(tx, readBlock=0)))
            with self.assertRaisesRegex(ValueError, "Version check"):
                dynamic_stats.replay_batch(folder, rows)
            run.save(out / "start.json", dict(height=3, currentBlockHash="3"))
            with patch.multiple(lab, LAB=local, OWNER=local / "batch.json", ROOT=root, NATIVE_CONFIG=None), \
                    patch.object(lab, "check_scope", return_value=set()), patch.object(lab, "up"), \
                    patch.object(lab, "clean") as clean, patch.object(report, "verified", return_value=rows), \
                    patch.object(dynamic_stats, "FIXED", {"Fixed-30": 30}), patch.object(dynamic_stats, "ONLINE", ()):
                with self.assertRaisesRegex(ValueError, "gap"):
                    with lab.batch_network(folder):
                        report.report(folder, False)
                clean.assert_not_called()
                self.assertTrue(lab.OWNER.exists())


if __name__ == "__main__":
    unittest.main()
