import tempfile
import time
import unittest
from pathlib import Path

from zeno import workstation
from zeno.events import schedule_earnings, upcoming_earnings


class EarningsCalendarTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        original = workstation.CALENDAR_FILE
        workstation.CALENDAR_FILE = Path(folder.name) / "calendar.json"
        self.addCleanup(setattr, workstation, "CALENDAR_FILE", original)

    def test_schedules_day_before_alert(self):
        res = schedule_earnings("aapl", "2030-01-15")
        self.assertTrue(res["ok"], res)
        rows = upcoming_earnings()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["title"], "Earnings: AAPL on 2030-01-15")
        alert_day = time.strftime("%Y-%m-%d", time.localtime(rows[0]["due_at"]))
        self.assertEqual(alert_day, "2030-01-14")

    def test_rejects_past_and_bad_dates(self):
        self.assertFalse(schedule_earnings("AAPL", "2000-01-01")["ok"])
        self.assertFalse(schedule_earnings("AAPL", "15-01-2030")["ok"])
        self.assertFalse(schedule_earnings("", "2030-01-15")["ok"])
        self.assertEqual(upcoming_earnings(), [])


class EarningsBrainTests(unittest.TestCase):
    def test_commands(self):
        from zeno.brain import Brain
        from zeno.memory import Memory

        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        original = workstation.CALENDAR_FILE
        workstation.CALENDAR_FILE = Path(folder.name) / "calendar.json"
        self.addCleanup(setattr, workstation, "CALENDAR_FILE", original)
        memory = Memory(Path(folder.name) / "m.db")
        self.addCleanup(memory.close)
        brain = Brain(memory)
        out = brain._handle_inner("earnings add TSLA | 2030-06-10")
        self.assertIn("Earnings alert saved", out)
        self.assertIn("TSLA", brain._handle_inner("earnings"))


if __name__ == "__main__":
    unittest.main()
