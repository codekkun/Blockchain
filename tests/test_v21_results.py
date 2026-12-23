import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "experiments"))

from v21_results import historical, triple, wave_stats


class ResultsV21Tests(unittest.TestCase):
    def test_replay_of_old_clumps(self):
        events = historical()
        self.assertEqual(
            [(e["trial"], e["height"]) for e in events],
            [(109, 372), (109, 377), (109, 388), (109, 393), (114, 354), (114, 381), (115, 1573)],
        )
        self.assertEqual({e["firstSkippedCut"] for e in events}, {2})
        self.assertFalse(events[-1]["priorHigh"])

    def test_triple_requires_two_expired_windows(self):
        first = {"arrivals": [0], "reason": "timeout"}
        local = {"arrivals": [400_000_000] * 10, "reason": "local10"}
        self.assertTrue(triple([first, local, local, local], 1))
        self.assertFalse(triple([first, local, local], 1))
        self.assertFalse(triple([dict(first, arrivals=[1]), local, local, local], 1))
        self.assertFalse(triple([first, local, local, dict(local, reason="idle")], 1))

    def test_wave_denominators(self):
        # All entered the ledger in wave 1, one split wave, one partial wave.
        rows = []
        for seq in [1, 2, 3]:
            for worker in range(10):
                h = None if seq == 3 and worker == 0 else seq + int(seq == 2 and worker < 5)
                code = None if h is None else 0
                rows.append((worker, seq, 0, 110, int(h is not None), 0, 0, h, 0, 0, 0, 100, code))
        observed = wave_stats(rows)
        self.assertEqual((observed["complete"], observed["split"], observed["valid"]), (2, 1, 29))
        self.assertEqual(observed["splitPct"], 50)
        self.assertEqual((observed["commitP95"], observed["receiptP95"]), (100, 110))
        with self.assertRaises(ValueError):
            wave_stats(rows[1:])
