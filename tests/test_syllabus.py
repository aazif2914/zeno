import time
import unittest

from zeno.suites import WorkspaceSuite
from zeno.syllabus import coverage_report, plan_subject


def _chapter(status, created_days_ago, subject="Math"):
    return {"subject": subject, "chapter": f"c{created_days_ago}{status}",
            "status": status, "created_at": time.time() - created_days_ago * 86400}


class PlanTests(unittest.TestCase):
    def test_behind_pace(self):
        # 4 done in 20 days = 0.2/day; 6 left -> 30 more days, exam in 10.
        chapters = [_chapter("done", 20) for _ in range(4)] + [_chapter("pending", 20) for _ in range(6)]
        info = plan_subject("Math", chapters, "2027-01-02", today="2026-12-23")
        self.assertEqual(info["status"], "behind")
        self.assertEqual(info["days_left"], 10)
        self.assertGreater(info["late_days"], 0)
        self.assertEqual(info["need_per_day"], 0.6)

    def test_on_track(self):
        chapters = [_chapter("done", 10) for _ in range(5)] + [_chapter("pending", 10) for _ in range(2)]
        info = plan_subject("Math", chapters, "2027-06-01", today="2026-12-23")
        self.assertEqual(info["status"], "on_track")
        self.assertLessEqual(info["late_days"], 0)

    def test_no_history(self):
        chapters = [_chapter("pending", 2) for _ in range(4)]
        info = plan_subject("Science", chapters, "2027-01-02", today="2026-12-23")
        self.assertEqual(info["status"], "no_history")
        self.assertEqual(info["need_per_day"], 0.4)

    def test_projection_without_exam(self):
        chapters = [_chapter("done", 10) for _ in range(2)] + [_chapter("pending", 10)]
        info = plan_subject("Math", chapters, "", today="2026-12-23")
        self.assertEqual(info["status"], "projected")
        self.assertTrue(info["projected"])

    def test_report_empty_and_full(self):
        self.assertIn("No syllabus tracked", coverage_report([], {}))
        chapters = [_chapter("done", 10), _chapter("pending", 10)]
        text = coverage_report(chapters, {"Math": "2027-01-02"}, today="2026-12-23")
        self.assertIn("Math: 1/2 done", text)


class SyllabusSuiteTests(unittest.TestCase):
    def test_upsert_mark_exam(self):
        suite = WorkspaceSuite(":memory:")
        self.addCleanup(suite.close)
        suite.syllabus_add("Math", "Algebra")
        suite.syllabus_add("Math", "Algebra", done=True)  # upsert to done
        rows = suite.syllabus_list()
        self.assertEqual((len(rows), rows[0]["status"]), (1, "done"))
        self.assertFalse(suite.syllabus_mark("Math", "Algebra"))  # already done
        suite.syllabus_add("Math", "Geometry")
        self.assertTrue(suite.syllabus_mark("Math", "Geometry"))
        suite.syllabus_set_exam("Math", "2027-01-02")
        self.assertEqual(suite.syllabus_exams(), {"Math": "2027-01-02"})
        with self.assertRaises(ValueError):
            suite.syllabus_set_exam("Math", "02-01-2027")
        with self.assertRaises(ValueError):
            suite.syllabus_add("", "x")


if __name__ == "__main__":
    unittest.main()
