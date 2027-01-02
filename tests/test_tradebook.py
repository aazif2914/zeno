import tempfile
import unittest
from pathlib import Path

from zeno.suites import WorkspaceSuite
from zeno.tradebook import fifo_summary, import_tradebook, parse_tradebook

ZERODHA = """symbol,isin,trade_date,exchange,segment,series,trade_type,auction,quantity,price,trade_id,order_id
RELIANCE,INE002A01018,2026-01-05 09:30:00,NSE,EQ,EQ,buy,,10,2500.5,T1,O1
RELIANCE,INE002A01018,2026-01-06 10:00:00,NSE,EQ,EQ,buy,,10,2400,T2,O2
RELIANCE,INE002A01018,2026-01-07 14:15:00,NSE,EQ,EQ,sell,,15,2600,T3,O3
TCS,INE467B01029,2026-01-08 11:00:00,NSE,EQ,EQ,sell,,5,4000,T4,O4
TCS,INE467B01029,2026-01-09 11:00:00,NSE,EQ,EQ,buy,,5,3900,T5,O5
"""


class ParseTests(unittest.TestCase):
    def test_zerodha_style_headers(self):
        parsed = parse_tradebook("\ufeff" + ZERODHA)
        self.assertTrue(parsed["ok"])
        self.assertEqual(len(parsed["rows"]), 5)
        first = parsed["rows"][0]
        self.assertEqual((first["symbol"], first["side"], first["qty"]), ("RELIANCE", "buy", 10.0))
        self.assertEqual(first["traded_at"], "2026-01-05 09:30:00")

    def test_rejects_non_tradebook(self):
        parsed = parse_tradebook("a,b\n1,2")
        self.assertFalse(parsed["ok"])
        self.assertIn("missing column", parsed["detail"])


class FifoTests(unittest.TestCase):
    def test_long_and_short_matching(self):
        fills = [
            {"id": 1, "symbol": "RELIANCE", "side": "buy", "qty": 10, "price": 2500.5, "traded_at": "2026-01-05"},
            {"id": 2, "symbol": "RELIANCE", "side": "buy", "qty": 10, "price": 2400, "traded_at": "2026-01-06"},
            {"id": 3, "symbol": "RELIANCE", "side": "sell", "qty": 15, "price": 2600, "traded_at": "2026-01-07"},
            {"id": 4, "symbol": "TCS", "side": "sell", "qty": 5, "price": 4000, "traded_at": "2026-01-08"},
            {"id": 5, "symbol": "TCS", "side": "buy", "qty": 5, "price": 3900, "traded_at": "2026-01-09"},
        ]
        stats = fifo_summary(fills)
        self.assertEqual(stats["realized"], 2495.0)
        self.assertEqual(stats["round_trips"], 3)
        self.assertEqual(stats["win_rate_pct"], 100.0)
        self.assertEqual(stats["open"], [{"symbol": "RELIANCE", "qty": 5.0, "avg_price": 2400.0}])


class ImportDedupeTests(unittest.TestCase):
    def test_reimport_is_noop(self):
        suite = WorkspaceSuite(":memory:")
        self.addCleanup(suite.close)
        first = import_tradebook(suite, ZERODHA)
        self.assertEqual(first["imported"], 5)
        self.assertEqual(first["stats"]["realized"], 2495.0)
        second = import_tradebook(suite, ZERODHA)
        self.assertEqual(second["imported"], 0)
        self.assertEqual(second["duplicates"], 5)
        self.assertEqual(len(suite.broker_fill_list()), 5)


class TradebookBrainTests(unittest.TestCase):
    def test_commands(self):
        from zeno.brain import Brain
        from zeno.memory import Memory

        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        memory = Memory(Path(folder.name) / "m.db")
        self.addCleanup(memory.close)
        brain = Brain(memory)
        csv_path = Path(folder.name) / "tradebook.csv"
        csv_path.write_text(ZERODHA, encoding="utf-8")
        out = brain._handle_inner(f'tradebook import "{csv_path}"')
        self.assertIn("imported 5 fill(s)", out)
        out = brain._handle_inner("tradebook")
        self.assertIn("realized", out)
        self.assertIn("RELIANCE", out)


if __name__ == "__main__":
    unittest.main()
