import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "experiments"))
from local_v2 import ARMS, Replay, batches, configuration, offline, validate_cuts
from run import spec


class V2Tests(unittest.TestCase):
    def test_design(self):
        plans = list(batches())
        self.assertEqual(len(plans),36)
        flat = [t for p in plans for t in p]
        self.assertEqual(len(flat),117)
        self.assertEqual(sum(spec(t)["test"]["rounds"][0]["txNumber"] for t in flat),1169100)
        for i in range(1,6):
            for s in ("sync","stagger","burst","fall"):
                rows = [t for t in flat if t["rep"]==i and t["scenario"]==s]
                self.assertEqual(len({t["seed"] for t in rows}),1)
                self.assertEqual({t["policy"] for t in rows}, set(ARMS)|({"Sparse-3"} if s=="stagger" else set()))
        for p in plans:
            self.assertEqual(len({(t["cutter"],str(t["parameters"])) for t in p}),1)

    def test_window_and_pressure(self):
        c = Replay(configuration("Rate-V2")[-1])
        for j in range(31):
            self.assertEqual(c.step(j,0),(10,15))
        self.assertEqual(c.step(31,0),(20,0))
        self.assertEqual(c.step(32,2),(50,0))
        for j in range(33,50):
            c.step(j,0)
        self.assertEqual(c.step(50,1),(26,0))
        self.assertEqual(c.step(201000000,0),(20,0))
        self.assertEqual(c.step(401000000,0),(10,15))

    def test_tampered_trace(self):
        cfg = configuration("Rate-V2")[-1]
        row = dict(height=8,reason="local10",at=12,high=False,arrivals=list(range(10)),
                   targets=[10]*10,inflight=[0]*10,delays=[15]*10)
        self.assertFalse(validate_cuts([row],{8:10},cfg))
        for bad in (dict(row,targets=[50]*10),dict(row,reason="idle"),dict(row,high=True)):
            with self.assertRaises(ValueError):
                validate_cuts([bad],{8:10},cfg)

    def test_old_trace(self):
        rows = {r["policy"]: r for r in offline() if r["scenario"]=="burst"}
        self.assertEqual(rows["Rate-V1"]["lowChanges"],434)
        self.assertEqual(rows["Rate-V2"]["lowChanges"],4)
        self.assertEqual(rows["Rate-V2"]["highChanges"],4)
