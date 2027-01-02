import tempfile
import unittest
from datetime import date
from pathlib import Path

from zeno.books import export_books, fiscal_range
from zeno.suites import WorkspaceSuite


class FiscalRangeTests(unittest.TestCase):
    def test_default_is_current_indian_fy(self):
        rng = fiscal_range(today=date(2026, 12, 23))
        self.assertEqual((rng["start"], rng["end"]), ("2026-04-01", "2027-03-31"))
        self.assertEqual(rng["label"], "2026-27")
        rng = fiscal_range(today=date(2026, 2, 1))
        self.assertEqual(rng["label"], "2025-26")

    def test_label_parsing(self):
        self.assertEqual(fiscal_range("2024-25")["start"], "2024-04-01")
        self.assertEqual(fiscal_range("FY 2023-2024")["end"], "2024-03-31")
        with self.assertRaises(ValueError):
            fiscal_range("last year maybe")


class ExportTests(unittest.TestCase):
    def setUp(self):
        self.suite = WorkspaceSuite(":memory:")
        self.addCleanup(self.suite.close)
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)

    def _seed(self):
        tid = self.suite.journal_log("AAPL", "long", 100, 95, 10, strategy="breakout")
        self.suite.journal_close(tid, 120)  # pnl = +200
        iid = self.suite.invoice_add("Acme", 5000, date.today().isoformat())
        self.suite.invoice_mark_paid(iid)
        self.suite.expense_add("VPS hosting", 100, date.today().isoformat(), "infra")

    def test_export_current_fy_totals(self):
        self._seed()
        res = export_books(self.suite, Path(self.tmp.name))
        self.assertTrue(res["ok"])
        self.assertEqual(res["totals"], {"trading_pnl": 200.0, "income": 5000.0,
                                         "expenses": 100.0, "net": 5100.0})
        folder = Path(res["dir"])
        for name in ("trades.csv", "invoices.csv", "expenses.csv", "summary.csv"):
            self.assertTrue((folder / name).is_file(), name)
        summary = (folder / "summary.csv").read_text(encoding="utf-8")
        self.assertIn("net,trading+income-expenses,5100.0", summary)
        trades = (folder / "trades.csv").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(trades), 2)  # header + one closed trade

    def test_past_fy_excludes_trades_and_invoices(self):
        self._seed()
        self.suite.expense_add("Old office chair", 50, "2020-06-01", "office")
        res = export_books(self.suite, Path(self.tmp.name), "2020-21")
        self.assertTrue(res["ok"])
        self.assertEqual(res["totals"], {"trading_pnl": 0.0, "income": 0.0,
                                         "expenses": 50.0, "net": -50.0})

    def test_invalid_label_is_reported(self):
        res = export_books(self.suite, Path(self.tmp.name), "not a year")
        self.assertFalse(res["ok"])
        self.assertIn("fiscal year", res["detail"].lower())


class BooksBrainTests(unittest.TestCase):
    def test_commands(self):
        from zeno.brain import Brain
        from zeno.memory import Memory

        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        memory = Memory(Path(folder.name) / "m.db")
        self.addCleanup(memory.close)
        brain = Brain(memory)
        out = brain._handle_inner("expense add Printer ink | 450 | 2026-12-20 | office")
        self.assertIn("#1", out)
        self.assertIn("Printer ink", brain._handle_inner("expenses"))
        out = brain._handle_inner("books export")
        self.assertIn("Books export", out)
        self.assertIn("Expenses: -450.00", out)


if __name__ == "__main__":
    unittest.main()
