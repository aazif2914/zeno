import unittest

from zeno.premarket import compile_brief, level_distance


class LevelDistanceTests(unittest.TestCase):
    def test_distances(self):
        self.assertEqual(level_distance(255, 250), "2.0% above")
        self.assertEqual(level_distance(240, 250), "4.0% below")
        self.assertEqual(level_distance(250, 0), "")
        self.assertEqual(level_distance(250, None), "")


class CompileBriefTests(unittest.TestCase):
    def test_full_brief(self):
        entries = [
            {"symbol": "AAPL", "price": 255, "change_pct": 1.2,
             "rule": {"buy_below": 250, "sell_above": 280},
             "news": ["Apple ships something", "Analyst note"]},
            {"symbol": "TSLA", "error": "No quote for TSLA right now."},
        ]
        text = compile_brief(entries, armed=True,
                             limits={"max_daily_loss": 200.0, "max_positions": 3},
                             today="2026-12-23")
        self.assertIn("Pre-market brief (2026-12-23)", text)
        self.assertIn("ARMED (paper)", text)
        self.assertIn("max_daily_loss=200.0", text)
        self.assertIn("• AAPL 255 (+1.2% vs open)", text)
        self.assertIn("buy<250 [2.0% above]", text)
        self.assertIn("sell>280 [8.9% below]", text)
        self.assertIn("– Apple ships something", text)
        self.assertIn("• TSLA: no quote", text)
        self.assertIn("schedule daily 08:45 premarket", text)

    def test_locked_and_empty(self):
        text = compile_brief([], locked=True, today="2026-12-23")
        self.assertIn("LOCKED (loss streak)", text)
        self.assertIn("Watchlist is empty", text)
        self.assertNotIn("not armed", text)

    def test_not_armed_default(self):
        self.assertIn("not armed", compile_brief([], today="2026-12-23"))


if __name__ == "__main__":
    unittest.main()
