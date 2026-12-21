"""Batch ownership and cleanup tests. No real containers or repository state."""
from contextlib import ExitStack
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "experiments"))
import lab
import recheck
import report
import run
import saturation


class Lifecycle(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(TemporaryDirectory())).resolve()
        self.lab = self.root / ".lab"
        self.lab.mkdir()
        self.folder = self.root / "runs" / "first"
        stack.enter_context(patch.multiple(lab, LAB=self.lab, OWNER=self.lab / "batch.json",
                                           ROOT=self.root, NATIVE_CONFIG=None))
        stack.enter_context(patch.multiple(run, LAB=self.lab, RUNS=self.folder.parent))
        stack.enter_context(patch.object(run, "check_space"))
        self.scope = stack.enter_context(patch.object(lab, "check_scope", return_value=set()))
        self.up = stack.enter_context(patch.object(lab, "up"))
        self.docker = stack.enter_context(patch.object(lab.subprocess, "run"))
        self.measure = stack.enter_context(patch.object(run, "measure"))
        self.export = stack.enter_context(patch.object(report, "report"))

    def test_export_before_clean_and_only_generated_targets(self):
        def before_export(*args):
            self.docker.assert_not_called()
            self.assertTrue(lab.OWNER.exists())
            (self.folder / "trials.csv").write_text("data")
            (self.lab / "initialized").touch()
            (self.lab / "organizations").mkdir()
            (self.lab / "unrelated").touch()

        self.export.side_effect = before_export
        run.campaign("fixed", "first", 42)
        self.export.assert_called_once_with(self.folder, False)
        self.docker.assert_called_once_with(lab.COMPOSE + ["down", "--volumes"], check=True)
        self.assertEqual((self.folder / "trials.csv").read_text(), "data")
        self.assertEqual({f.name for f in self.lab.iterdir()}, {"unrelated"})

    def test_failed_report_retains_ownership_and_allows_retry(self):
        self.export.side_effect = OSError("no space")
        with self.assertRaises(OSError):
            run.campaign("fixed", "first", 42)
        self.assertEqual(lab.owner()["folder"], str(self.folder))
        with self.assertRaisesRegex(RuntimeError, "Existing deployment"):
            run.campaign("fixed", "second", 43)
        self.docker.assert_not_called()
        self.export.side_effect = None
        run.campaign("fixed", "first", 42)
        self.docker.assert_called_once()

    def test_interrupted_during_measurement_keeps_network(self):
        self.measure.side_effect = KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            run.campaign("fixed", "first", 42)
        self.export.assert_not_called()
        self.docker.assert_not_called()
        self.assertTrue(lab.OWNER.exists())

    def test_already_cleaned_batch_is_offline(self):
        plan = run.schedule("fixed", 42)
        folder = run.trial_dir(self.folder, 1, plan[0])
        folder.mkdir(parents=True)
        run.save(self.folder / "plan.json", plan)
        (folder / "result.json").touch()
        run.campaign("fixed", "first", 42)
        self.export.assert_called_once_with(self.folder, False)
        self.up.assert_not_called()
        self.docker.assert_not_called()
        self.scope.assert_not_called()
        (folder / "result.json").unlink()
        with self.assertRaisesRegex(RuntimeError, "Original ledger unavailable"):
            run.campaign("fixed", "first", 42)
        self.up.assert_not_called()

    def test_manual_network_and_other_checkout_are_protected(self):
        self.scope.return_value = set(lab.LEDGERS.values())
        with self.assertRaisesRegex(RuntimeError, "Existing deployment"):
            run.campaign("fixed", "first", 42)
        self.scope.side_effect = RuntimeError("other checkout")
        with self.assertRaisesRegex(RuntimeError, "other checkout"):
            lab.clean()
        self.docker.assert_not_called()

    def test_failed_removal_preserves_local_state(self):
        (self.lab / "initialized").touch()
        self.scope.return_value = {"fedchain22_peer1"}
        with self.assertRaisesRegex(RuntimeError, "removal incomplete"):
            lab.clean()
        self.assertTrue((self.lab / "initialized").exists())

    def test_saturation_preloads_or_uses_explicit_kept_network(self):
        run.campaign("saturation", "first", 42, keep=True)
        self.assertEqual(self.measure.call_args.args[2], run.preload(42)[1:])
        self.docker.assert_not_called()
        self.scope.side_effect = [set(lab.LEDGERS.values()), set(lab.LEDGERS.values()), set()]
        (self.lab / "initialized").touch()
        run.campaign("saturation", "second", 43, previous=self.folder)
        self.assertEqual(self.measure.call_args.args[2], [])
        self.docker.assert_called_once()

    def test_preload_versions_must_match(self):
        setup = self.folder / "preload-W4"
        setup.mkdir(parents=True)
        data = {"n": 1}
        run.save(setup / "trial.json", run.preload(42)[1])
        run.save(setup / "result.json", data)
        tx = dict(org="w001", height=15, index=0, code=0)
        (setup / "blocks.jsonl").write_text(json.dumps(tx))
        run.save(self.folder / "initial-versions.json", {"w001": [10, 0]})
        with patch.object(saturation, "audit", return_value=data):
            with self.assertRaisesRegex(ValueError, "differ from preload"):
                saturation.analyze(self.folder, [])
            run.save(self.folder / "initial-versions.json", {"w001": [15, 0]})
            with patch.object(saturation, "boundaries", return_value={}):
                self.assertEqual(saturation.analyze(self.folder, [])["preload"], [data])

    def test_recheck_uses_own_setup_and_both_original_trials(self):
        plan = run.schedule("w4", 77)
        self.folder.mkdir(parents=True)
        run.save(self.folder / "plan.json", plan)
        for i, trial in enumerate(plan, 1):
            out = run.trial_dir(self.folder, i, trial)
            out.mkdir()
            (out / "result.json").touch()
        setup = self.folder / "preload-W3"
        setup.mkdir()
        run.save(setup / "trial.json", run.preload(77)[0])
        with patch.object(recheck, "RUNS", self.folder.parent):
            recheck.recheck(self.folder, 3, 50)
        dest, measured, preloads = self.measure.call_args.args[:3]
        self.assertEqual(dest, self.folder / "recheck-3-50")
        self.assertEqual(measured, [t for t in plan if t["rep"] == 3 and t["count"] == 50])
        self.assertEqual(preloads, run.preload(77))
        self.export.assert_called_once_with(dest, False)
        self.docker.assert_called_once()

    def test_cleanup_cannot_remove_the_results_directory(self):
        with self.assertRaisesRegex(ValueError, "outside"):
            run.execute_batch(self.lab / "builder", run.schedule("fixed", 42), [])
        self.up.assert_not_called()
        self.docker.assert_not_called()


class DockerScope(unittest.TestCase):
    @patch.object(lab, "LAB", lab.ROOT / ".lab")
    def test_other_checkout_and_foreign_volume_are_rejected_before_down(self):
        config = json.dumps({"name": lab.PROJECT,
                             "volumes": {k: {"name": v} for k, v in lab.LEDGERS.items()}})
        other = json.dumps([{"Config": {"Labels": {"com.docker.compose.project.working_dir": str(lab.ROOT)}}}])
        foreign = json.dumps([{"Name": "fedchain22_peer1", "Labels": {}}])
        for pattern, responses in [
            ("different checkout", [config, "abc", other]),
            ("Unrecognized ledger", [config, "", "fedchain22_peer1", foreign]),
            ("Unexpected project", [json.dumps({"name": "elsewhere", "volumes": {}})]),
        ]:
            with self.subTest(pattern=pattern), patch.object(lab, "output", side_effect=responses), \
                    patch.object(lab.subprocess, "run") as docker:
                with self.assertRaisesRegex(RuntimeError, pattern):
                    lab.clean()
                docker.assert_not_called()
