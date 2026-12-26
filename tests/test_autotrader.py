import unittest

from zeno.autotrader import AutoTrader


class _FakeBroker:
    def __init__(self):
        self.orders = []

    def __call__(self, symbol, qty, side):
        self.orders.append((symbol, qty, side))
        return {"status": "accepted"}


class AutoTraderTests(unittest.TestCase):
    def _armed(self, broker):
        trader = AutoTrader(place_order=broker, clock=lambda: 10000.0)
        trader.arm({"max_daily_loss": 100.0, "max_positions": 2, "cooldown_s": 300})
        return trader

    def test_unarmed_tick_does_nothing(self):
        broker = _FakeBroker()
        trader = AutoTrader(place_order=broker)
        res = trader.tick([{"symbol": "AAPL", "buy_below": 250, "qty": 1}], {"AAPL": 200})
        self.assertFalse(res["armed"])
        self.assertEqual(broker.orders, [])

    def test_buy_below_threshold_executes_and_cools_down(self):
        broker = _FakeBroker()
        logged = []
        trader = self._armed(broker)
        trader.log_trade = logged.append
        rule = {"symbol": "AAPL", "buy_below": 250, "sell_above": 300, "qty": 5}
        res = trader.tick([rule], {"AAPL": 240})
        self.assertEqual(broker.orders, [("AAPL", 5.0, "buy")])
        self.assertEqual(logged[0]["side"], "buy")
        res2 = trader.tick([rule], {"AAPL": 240})
        self.assertEqual(len(broker.orders), 1)  # cooldown blocks repeat
        self.assertEqual(res2["decisions"][0]["detail"], "cooldown active")

    def test_daily_loss_kill_switch_disarms(self):
        broker = _FakeBroker()
        trader = self._armed(broker)
        res = trader.tick([{"symbol": "AAPL", "buy_below": 250, "qty": 1}],
                          {"AAPL": 200}, todays_pnl=-150.0)
        self.assertFalse(res["armed"])
        self.assertIn("Daily loss limit", res["detail"])
        self.assertEqual(broker.orders, [])

    def test_max_positions_blocks_buy(self):
        broker = _FakeBroker()
        trader = self._armed(broker)
        res = trader.tick([{"symbol": "AAPL", "buy_below": 250, "qty": 1}],
                          {"AAPL": 200}, open_positions=2)
        self.assertEqual(res["decisions"][0]["action"], "blocked")
        self.assertEqual(broker.orders, [])

    def test_sell_above_threshold(self):
        broker = _FakeBroker()
        trader = self._armed(broker)
        trader.tick([{"symbol": "AAPL", "sell_above": 300, "qty": 2}], {"AAPL": 310})
        self.assertEqual(broker.orders, [("AAPL", 2.0, "sell")])

    def test_arm_validation(self):
        trader = AutoTrader(place_order=_FakeBroker())
        with self.assertRaises(ValueError):
            trader.arm({"max_daily_loss": 0})
        with self.assertRaises(ValueError):
            trader.arm({"max_positions": 99})


if __name__ == "__main__":
    unittest.main()
