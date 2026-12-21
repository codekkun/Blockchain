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
