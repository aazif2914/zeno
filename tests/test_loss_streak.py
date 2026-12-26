import tempfile
import unittest
from pathlib import Path

from zeno.autotrader import AutoTrader
from zeno.trader_tools import loss_streak


def _closed(pnl, ts, status="closed"):
    return {"status": status, "pnl": pnl, "closed_at": ts}


class LossStreakTests(unittest.TestCase):
    def test_counts_only_trailing_losses(self):
        trades = [_closed(50, 1), _closed(-10, 2), _closed(-20, 3), _closed(-5, 4)]
        res = loss_streak(trades)
        self.assertEqual(res["streak"], 3)
        self.assertTrue(res["locked"])
        self.assertIn("revenge-trade", res["text"])

    def test_win_breaks_streak(self):
        trades = [_closed(-10, 1), _closed(-20, 2), _closed(30, 3), _closed(-5, 4)]
        self.assertEqual(loss_streak(trades)["streak"], 1)
        self.assertFalse(loss_streak(trades)["locked"])

    def test_open_and_missing_pnl_ignored(self):
        trades = [_closed(-10, 1), _closed(None, 2), _closed(99, 3, status="open")]
        self.assertEqual(loss_streak(trades)["streak"], 1)


class _FakeBroker:
    def __call__(self, symbol, qty, side):
        return {"status": "accepted"}


class AutoTraderLockTests(unittest.TestCase):
    def test_lock_blocks_arm_and_tick_until_unlock(self):
        trader = AutoTrader(place_order=_FakeBroker(), clock=lambda: 100.0)
        trader.lock("3 losses in a row")
        with self.assertRaises(ValueError):
            trader.arm({"max_daily_loss": 100})
        res = trader.tick([{"symbol": "AAPL", "buy_below": 250, "qty": 1}], {"AAPL": 200})
        self.assertFalse(res["armed"])
        self.assertIn("locked", res["detail"].lower())
        trader.unlock()
        trader.arm({"max_daily_loss": 100})
        self.assertTrue(trader.armed)

    def test_tick_locks_on_streak(self):
        trader = AutoTrader(place_order=_FakeBroker(), clock=lambda: 100.0)
        trader.arm({"max_daily_loss": 100})
        res = trader.tick([], {}, loss_streak=3)
        self.assertTrue(res["locked"])
        self.assertTrue(trader.locked)
        self.assertFalse(trader.armed)


class LossStreakBrainTests(unittest.TestCase):
    def test_journal_close_warns_and_status_reports(self):
        from zeno.brain import Brain
        from zeno.memory import Memory

        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        memory = Memory(Path(folder.name) / "m.db")
        self.addCleanup(memory.close)
        brain = Brain(memory)
        brain._autotrader_state = AutoTrader(place_order=_FakeBroker())
        for _ in range(2):
            tid = brain.suite.journal_log("AAPL", "long", 100, 95, 1)
            brain.suite.journal_close(tid, 90)  # two closed losses already
        brain.suite.journal_log("AAPL", "long", 100, 95, 1)
        out = brain._handle_inner("journal close 3 80")  # third loss via command
        self.assertIn("revenge-trade", out)
        status = brain._handle_inner("autotrader status")
        self.assertIn("LOCKED", status)
        self.assertIn("unlocked", brain._handle_inner("autotrader unlock"))


if __name__ == "__main__":
    unittest.main()
