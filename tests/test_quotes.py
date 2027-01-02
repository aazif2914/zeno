import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from zeno.entrepreneur_tools import quote_check
from zeno.suites import WorkspaceSuite


class QuoteLedgerTests(unittest.TestCase):
    def setUp(self):
        self.suite = WorkspaceSuite(":memory:")
        self.addCleanup(self.suite.close)

    def test_days_and_date_validity(self):
        qid = self.suite.quote_add("Acme", 5000, "10")
        self.assertEqual(self.suite.quote_list()[0]["id"], qid)
        expected = (date.today() + timedelta(days=10)).isoformat()
        self.assertEqual(self.suite.quote_list()[0]["valid_until"], expected)
        future = (date.today() + timedelta(days=3)).isoformat()
        self.suite.quote_add("Beta", 100, future)
        self.assertEqual(self.suite.quote_list()[0]["valid_until"], future)

    def test_validation_and_status(self):
        with self.assertRaises(ValueError):
            self.suite.quote_add("", 100, "5")
        with self.assertRaises(ValueError):
            self.suite.quote_add("X", 0, "5")
        with self.assertRaises(ValueError):
            self.suite.quote_add("X", 100, "2000-01-01")
        qid = self.suite.quote_add("X", 100, "5")
        self.assertTrue(self.suite.quote_set_status(qid, "accepted"))
        self.assertFalse(self.suite.quote_set_status(999, "lost"))
        with self.assertRaises(ValueError):
            self.suite.quote_set_status(qid, "maybe")


class QuoteCheckTests(unittest.TestCase):
    def test_buckets(self):
        today = date(2026, 12, 23)
        rows = [
            {"id": 1, "customer": "Tomorrow", "amount": 100, "status": "open",
             "valid_until": "2026-12-24"},
            {"id": 2, "customer": "Expired", "amount": 200, "status": "open",
             "valid_until": "2026-12-20"},
            {"id": 3, "customer": "Safe", "amount": 300, "status": "open",
             "valid_until": "2027-01-30"},
            {"id": 4, "customer": "Accepted", "amount": 400, "status": "accepted",
             "valid_until": "2026-12-20"},
        ]
        res = quote_check(rows, today="2026-12-23")
        self.assertEqual([r["id"] for r in res["rows"]], [2, 1])
        self.assertEqual(res["rows"][0]["stage"], "expired")
        self.assertIn("expired 3 day(s) ago", res["rows"][0]["draft"])
        self.assertIn("valid until 2026-12-24", res["rows"][1]["draft"])

    def test_all_clear(self):
        res = quote_check([{"customer": "A", "amount": 1, "status": "open",
                            "valid_until": "2027-01-01"}], today="2026-12-23")
        self.assertIn("No quotes expiring", res["text"])


class QuoteBrainTests(unittest.TestCase):
    def test_commands(self):
        from zeno.brain import Brain
        from zeno.memory import Memory

        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        memory = Memory(Path(folder.name) / "m.db")
        self.addCleanup(memory.close)
        brain = Brain(memory)
        out = brain._handle_inner("quote add Acme | 5000 | 1 | website redesign")
        self.assertIn("#1", out)
        self.assertIn("Acme", brain._handle_inner("quotes"))
        self.assertIn("expires tomorrow", brain._handle_inner("quote check"))
        self.assertIn("accepted", brain._handle_inner("quote accept 1"))
        self.assertIn("No quotes expiring", brain._handle_inner("quote check"))


if __name__ == "__main__":
    unittest.main()
