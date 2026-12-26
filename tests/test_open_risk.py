import tempfile
import unittest
from pathlib import Path

from zeno.trader_tools import open_risk


class OpenRiskTests(unittest.TestCase):
    def test_totals_and_warnings(self):
        trades = [
            {"id": 1, "symbol": "AAPL", "side": "long", "entry": 100, "stop": 95, "qty": 10, "status": "open"},
            {"id": 2, "symbol": "TSLA", "side": "long", "entry": 200, "stop": 190, "qty": 10, "status": "open"},
            {"id": 3, "symbol": "OLD", "side": "long", "entry": 50, "stop": 40, "qty": 100, "status": "closed"},
        ]
        res = open_risk(trades, 10000)
        self.assertEqual(res["total"], 150.0)
        self.assertEqual(res["total_pct"], 1.5)
        self.assertEqual(len(res["positions"]), 2)
        self.assertEqual(res["warnings"], [])

    def test_pct_caps_warn(self):
        trades = [
            {"id": 1, "symbol": "AAPL", "side": "long", "entry": 100, "stop": 90, "qty": 30, "status": "open"},
            {"id": 2, "symbol": "MSFT", "side": "short", "entry": 100, "stop": 110, "qty": 30, "status": "open"},
        ]
        res = open_risk(trades, 5000)  # 600 of 5000 = 12% > 6% cap
        self.assertEqual(res["total"], 600.0)
        self.assertTrue(any("exceeds" in w for w in res["warnings"]))
        self.assertTrue(any("AAPL" in w for w in res["warnings"]))

    def test_validation_and_empty(self):
        with self.assertRaises(ValueError):
            open_risk([], 0)
        with self.assertRaises(ValueError):
            open_risk([], "lots")
        self.assertIn("nothing at risk", open_risk([], 5000)["text"])


class OpenRiskBrainTests(unittest.TestCase):
    def test_command(self):
        from zeno.brain import Brain
        from zeno.memory import Memory

        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        memory = Memory(Path(folder.name) / "m.db")
        self.addCleanup(memory.close)
        brain = Brain(memory)
        brain.suite.journal_log("AAPL", "long", 100, 95, 10)
        out = brain._handle_inner("open risk 10000")
        self.assertIn("Open risk: 50.00", out)
        self.assertIn("AAPL", out)


if __name__ == "__main__":
    unittest.main()
