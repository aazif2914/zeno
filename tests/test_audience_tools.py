import tempfile
import unittest
from pathlib import Path

from zeno import entrepreneur_tools, trader_tools, worksheet


class TraderToolsTests(unittest.TestCase):
    def test_kelly_and_position_size(self):
        # p=0.6, b=2 -> f* = 0.6 - 0.4/2 = 0.4
        self.assertAlmostEqual(trader_tools.kelly_fraction(0.6, 200, 100), 0.4)
        self.assertEqual(trader_tools.kelly_fraction(0.3, 100, 100), 0.0)
        size = trader_tools.kelly_position_size(100000, 0.6, 200, 100, 50, 48)
        # risk = 100000 * 0.4 * 0.5 = 20000; per-share risk 2 -> qty 10000
        self.assertAlmostEqual(size["qty"], 10000.0)
        with self.assertRaises(ValueError):
            trader_tools.kelly_position_size(100000, 0.6, 200, 100, 50, 50)

    def test_r_multiples_and_report(self):
        trades = [
            {"entry": 100, "stop": 90, "qty": 10, "pnl": 200},    # +2R
            {"entry": 50, "stop": 55, "qty": 20, "pnl": -100},    # -1R
            {"entry": 10, "stop": 9, "qty": 5, "pnl": None},      # open: skipped
        ]
        stats = trader_tools.trade_r_multiples(trades)
        self.assertEqual(stats["count"], 2)
        self.assertAlmostEqual(stats["expectancy_r"], 0.5)
        self.assertAlmostEqual(stats["win_rate"], 0.5)
        report = trader_tools.risk_report(trades)
        self.assertIn("expectancy +0.50R", report["text"])


    def test_kelly_from_spec(self):
        res = trader_tools.kelly_from_spec("100000 60 200 100 50 48")
        self.assertTrue(res["ok"])
        self.assertIn("qty 10000.0", res["text"])
        self.assertFalse(trader_tools.kelly_from_spec("100000 60")["ok"])


class EntrepreneurToolsTests(unittest.TestCase):
    def test_invoice_totals_and_html(self):
        items = [{"desc": "Web design", "qty": 2, "price": 500},
                 {"desc": "Hosting (yr)", "qty": 1, "price": 120}]
        html_text = entrepreneur_tools.invoice_html("Studio", "Acme", items,
                                                    tax_pct=10, invoice_no="42")
        self.assertIn("Acme", html_text)
        self.assertIn("1,120.00" if "1,120.00" in html_text else "1120.00", html_text)
        totals = entrepreneur_tools.invoice_totals(items, tax_pct=10)
        self.assertAlmostEqual(totals["total"], 1232.0)

    def test_invoice_from_spec_writes_file(self):
        with tempfile.TemporaryDirectory() as directory:
            res = entrepreneur_tools.invoice_from_spec(
                "Acme | Web design:2:500; Hosting:1:120", Path(directory))
            self.assertTrue(res["ok"])
            self.assertTrue(Path(res["path"]).exists())
            self.assertIn("1120", res["text"])

    def test_followup_digest_groups_by_due(self):
        deals = [
            {"name": "Beta", "company": "BetaCo", "due_date": "2026-12-20", "value": 9000},
            {"name": "Gamma", "due_date": "2026-12-22", "value": 100},
            {"name": "Delta", "due_date": "2026-12-25"},
        ]
        res = entrepreneur_tools.followup_digest(deals, today="2026-12-22")
        self.assertIn("Overdue", res["text"])
        self.assertIn("Beta", res["text"])
        self.assertIn("Due today", res["text"])
        self.assertEqual(res["data"]["overdue"], 1)


class WorksheetTests(unittest.TestCase):
    def test_fill_blank_masks_and_keys(self):
        passage = ("Photosynthesis is the process by which green plants "
                   "convert sunlight and carbon dioxide into oxygen and glucose energy.")
        res = worksheet.make_fill_blank(passage, num=3)
        self.assertTrue(res["ok"])
        self.assertEqual(len(res["answers"]), 3)
        self.assertIn("____", res["exercise"])
        for answer in res["answers"]:
            self.assertIn(answer, res["text"].split("Answer key:")[1])

    def test_short_passage_rejected(self):
        self.assertFalse(worksheet.make_fill_blank("too short")["ok"])


if __name__ == "__main__":
    unittest.main()
