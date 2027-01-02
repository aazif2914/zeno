import tempfile
import time
import unittest
from pathlib import Path

from zeno.entrepreneur_tools import reorder_list
from zeno.suites import WorkspaceSuite


class ReorderTests(unittest.TestCase):
    def test_old_won_deals_are_listed_with_drafts(self):
        now = time.time()
        deals = [
            {"name": "Priya", "company": "Acme", "value": 5000, "updated_at": now - 40 * 86400},
            {"name": "Rahul", "company": "", "value": 0, "updated_at": now - 5 * 86400},
            {"name": "Old Client", "company": "Xyz", "value": 100, "updated_at": now - 90 * 86400},
        ]
        res = reorder_list(deals, days=30, now=now)
        names = [r["name"] for r in res["rows"]]
        self.assertEqual(names, ["Old Client", "Priya"])
        self.assertIn("90 days", res["text"])
        self.assertIn("Would you like to reorder", res["rows"][0]["draft"])

    def test_custom_days(self):
        now = time.time()
        deals = [{"name": "A", "updated_at": now - 10 * 86400}]
        self.assertEqual(len(reorder_list(deals, days=7, now=now)["rows"]), 1)
        self.assertEqual(len(reorder_list(deals, days=30, now=now)["rows"]), 0)


class InventoryTests(unittest.TestCase):
    def setUp(self):
        self.suite = WorkspaceSuite(":memory:")
        self.addCleanup(self.suite.close)

    def test_set_adjust_low(self):
        self.suite.inventory_set("Red paint", 10, 4)
        self.assertEqual(self.suite.inventory_low(), [])
        row = self.suite.inventory_adjust("Red paint", -7)
        self.assertEqual(row["qty"], 3)
        low = self.suite.inventory_low()
        self.assertEqual(low[0]["name"], "Red paint")
        self.suite.inventory_adjust("Red paint", -100)  # never negative
        self.assertEqual(self.suite.inventory_list()[0]["qty"], 0)

    def test_upsert_and_missing(self):
        self.suite.inventory_set("Glue", 5, 1)
        self.suite.inventory_set("Glue", 9, 2)
        rows = self.suite.inventory_list()
        self.assertEqual((len(rows), rows[0]["qty"], rows[0]["low_at"]), (1, 9.0, 2.0))
        self.assertIsNone(self.suite.inventory_adjust("Nope", 1))
        with self.assertRaises(ValueError):
            self.suite.inventory_set("", 1)
        with self.assertRaises(ValueError):
            self.suite.inventory_set("X", -1)


class ReorderBrainTests(unittest.TestCase):
    def test_commands(self):
        from zeno.brain import Brain
        from zeno.memory import Memory

        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        memory = Memory(Path(folder.name) / "m.db")
        self.addCleanup(memory.close)
        brain = Brain(memory)
        self.assertIn("Glue = 5", brain._handle_inner("inventory set Glue | 5 | 2"))
        self.assertIn("now 1", brain._handle_inner("inventory adjust Glue | -4"))
        self.assertIn("Low stock", brain._handle_inner("inventory low"))
        did = brain.suite.deal_add("Priya", "Acme", 5000, stage="won")
        with brain.suite._connect() as conn:
            conn.execute("UPDATE deals SET updated_at=? WHERE id=?", (time.time() - 45 * 86400, did))
        out = brain._handle_inner("reorder list")
        self.assertIn("Priya", out)
        self.assertIn("Draft:", out)


if __name__ == "__main__":
    unittest.main()
