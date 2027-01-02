import tempfile
import unittest
from pathlib import Path

from zeno.entrepreneur_tools import payment_chase
from zeno.suites import WorkspaceSuite


class InvoiceLedgerTests(unittest.TestCase):
    def setUp(self):
        self.suite = WorkspaceSuite(":memory:")
        self.addCleanup(self.suite.close)

    def test_add_list_paid_summary(self):
        iid = self.suite.invoice_add("Acme Traders", 5000, "2026-12-30", "web design")
        self.assertGreater(iid, 0)
        rows = self.suite.invoice_list(status="issued")
        self.assertEqual(rows[0]["customer"], "Acme Traders")
        summary = self.suite.invoice_summary()
        self.assertEqual(summary["outstanding_total"], 5000.0)
        self.assertTrue(self.suite.invoice_mark_paid(iid))
        self.assertFalse(self.suite.invoice_mark_paid(iid))
        self.assertEqual(self.suite.invoice_summary()["paid_total"], 5000.0)

    def test_validation(self):
        with self.assertRaises(ValueError):
            self.suite.invoice_add("", 100, "2026-12-30")
        with self.assertRaises(ValueError):
            self.suite.invoice_add("X", 0, "2026-12-30")
        with self.assertRaises(ValueError):
            self.suite.invoice_add("X", 100, "30-12-2026")


class PaymentChaseTests(unittest.TestCase):
    def _rows(self):
        return [
            {"id": 1, "customer": "Soon", "amount": 1000, "due_date": "2026-12-28", "status": "issued"},
            {"id": 2, "customer": "Today Co", "amount": 2000, "due_date": "2026-12-26", "status": "issued"},
            {"id": 3, "customer": "Late Week", "amount": 3000, "due_date": "2026-12-18", "status": "issued"},
            {"id": 4, "customer": "Very Late", "amount": 4000, "due_date": "2026-12-05", "status": "issued"},
            {"id": 5, "customer": "Far Future", "amount": 9000, "due_date": "2027-06-01", "status": "issued"},
            {"id": 6, "customer": "Paid Up", "amount": 7000, "due_date": "2026-12-01", "status": "paid"},
        ]

    def test_buckets_and_escalation(self):
        res = payment_chase(self._rows(), today="2026-12-26")
        stages = {r["id"]: r["stage"] for r in res["data"]["rows"]}
        self.assertEqual(stages[1], "upcoming")
        self.assertEqual(stages[2], "due_today")
        self.assertEqual(stages[3], "overdue_7")
        self.assertEqual(stages[4], "overdue_14")
        self.assertNotIn(5, stages)
        self.assertNotIn(6, stages)
        self.assertEqual(res["data"]["outstanding"], 10000.0)
        self.assertIn("firm reminder", res["text"])

    def test_empty_is_clear(self):
        res = payment_chase([], today="2026-12-26")
        self.assertEqual(res["data"]["count"], 0)
        self.assertIn("clear", res["text"])


class PaymentChaseBrainTests(unittest.TestCase):
    def test_commands(self):
        from zeno.brain import Brain
        from zeno.memory import Memory

        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        memory = Memory(Path(folder.name) / "m.db")
        self.addCleanup(memory.close)
        brain = Brain(memory)
        if True:
            from datetime import date as _d

            out = brain._handle_inner(f"invoice add Acme Traders | 5000 | {_d.today().isoformat()}")
            self.assertIn("#1", out)
            out = brain._handle_inner("payment chase")
            self.assertIn("due today", out)
            out = brain._handle_inner("invoice paid 1")
            self.assertIn("marked paid", out)
            out = brain._handle_inner("payment chase")
            self.assertIn("clear", out)


if __name__ == "__main__":
    unittest.main()
