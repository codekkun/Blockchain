"""Small, deterministic fixture at the boundary between the SDK audit and demo."""
import csv
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "experiments"))
import quick


class QuickExport(unittest.TestCase):
    def test_world_state_uses_ledger_order_and_ignores_rejected_updates(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path / "end.json").write_text('{"height":15}')
            with (path / "joined.csv").open("w", newline="") as f:
                w = csv.writer(f)
                w.writerow(("org", "hash", "seq", "planned", "height", "index", "code"))
                w.writerows([("org21", "b"*24, 171, 850, 13, 0, 0), ("org21","a"*24, 161, 740, 12, 2, 0),
                             ("org21", "c"*24, 181, 965, 14, 1, 11), ("org22", "d"*24, 172, 880, 14, 3, 0)])
            model = dict(round=171, curHashId="b"*24, sparseVector=[0]*100,
                         localModelBlock=dict(modelType="local", organization="org21", timestamp="850",
                                              prevHashId="a"*24, modelUrl="./org21/"+"b"*24))
            with patch.object(quick.lab, "status", return_value={"height":15}), \
                    patch.object(quick.lab, "output", return_value=json.dumps(model)) as query:
                quick.query_model(path, "org21")
                self.assertEqual([c.args[-2:] for c in query.call_args_list], [("1","org21"), ("2","org21")])
            source = quick.read(path / "readback.json")
            public = quick.check_model(path, source)
            self.assertNotIn("sparseVector", json.dumps(public))
            self.assertEqual([r["height"] for r in public["versions"]], [12, 13])
            source["answers"][1]["round"] = 181
            with self.assertRaisesRegex(ValueError, "disagree"):
                quick.check_model(path, source)
            source["answers"][0]["round"] = 181
            with self.assertRaisesRegex(ValueError, "differs"):
                quick.check_model(path, source)
            for org in ("org100", "org01", "unknown"):
                with self.assertRaisesRegex(ValueError, "organization"):
                    quick.query_model(path, org)

    def test_rejects_non_switch_runs_before_reading_records(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "manifest.json").write_text("{}")
            (folder / "plan.json").write_text(json.dumps(quick.schedule("fixed", 42)))
            with self.assertRaisesRegex(ValueError, "switch"):
                quick.pack(folder)

    def test_relative_only_output_with_verified_totals(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            out = folder / "01-W3-10-100"
            out.mkdir()

            def save(path, content):
                path.write_text(json.dumps(content))

            save(folder / "manifest.json", dict(git="c"*40, dirty=False, backend="native", private="OMIT"))
            save(folder / "plan.json", quick.schedule("switch", 42))
            save(out / "origin", 90000)
            save(out / "start.json", dict(height=7))
            save(out / "end.json", dict(height=133))
            save(out / "switches.json", [
                dict(block=47, command=94000, effective=94050, count=50, timeout="200ms"),
                dict(block=62, command=101000, effective=101090, count=10, timeout="4s")])
            with (out / "joined.csv").open("w", newline="") as f:
                w = csv.writer(f)
                w.writerow(("worker", "seq", "sent", "final", "status", "height", "index",
                            "commit", "code", "txid"))
                for j in range(180):
                    h = j+7 if j < 40 else 48+(j-40)//5 if j < 110 else j-110+63
                    slots = 50 if 40 <= j < 110 else 10
                    for worker in range(10):
                        sent = 90000+100*j
                        idx = (10*j+worker) % slots
                        commit = sent+100*((slots-idx-1)//10+1)
                        if j == 179 and worker == 9:
                            w.writerow((worker, j+1, sent, sent+30, "failed", "", "", "", "", "OMIT"))
                        else:
                            w.writerow((worker, j+1, sent, commit+4, "success", h, idx, commit, 0, "OMIT"))
            audit = dict(label=out.name, n=1800, valid=1799, other=0, switches=2)
            with patch.object(quick, "verified", return_value=[audit]) as verify:
                obj = quick.pack(folder)
                verify.assert_called_once_with(folder)
                self.assertNotIn("OMIT", json.dumps(obj))
                self.assertEqual(obj["requests"][0], [0, 1, 0, 104, 1, 7, 0, 100, 0])
                self.assertEqual(obj["requests"][-1][-4:], [None]*4)
                self.assertEqual(obj["changes"][0], [47, 4000, 4050, 50, 200])
                audit["valid"] += 1
                with self.assertRaisesRegex(ValueError, "count"):
                    quick.pack(folder)


if __name__ == "__main__":
    unittest.main()
