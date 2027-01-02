import unittest

from zeno.parent_notes import weak_subject_notes
from zeno.suites import WorkspaceSuite


def _m(student, subject, score, mx, ts=1.0):
    return {"student": student, "subject": subject, "score": score,
            "max_score": mx, "created_at": ts}


class ParentNotesTests(unittest.TestCase):
    def test_weakest_subject_and_class_average(self):
        marks = [
            _m("Asha", "Math", 80, 100), _m("Asha", "Science", 35, 100),
            _m("Ravi", "Math", 60, 100), _m("Ravi", "Science", 90, 100),
        ]
        res = weak_subject_notes(marks)
        self.assertTrue(res["ok"])
        by = {n["student"]: n for n in res["notes"]}
        self.assertEqual(by["Asha"]["weakest"], "Science")
        self.assertEqual(by["Asha"]["class_avg"], 62.5)
        self.assertTrue(by["Asha"]["below_pass"])
        self.assertIn("needs urgent support", by["Asha"]["tone"])
        self.assertEqual(by["Ravi"]["weakest"], "Math")
        self.assertIn("Hello, this is a note about Asha", by["Asha"]["draft"])

    def test_latest_mark_wins(self):
        marks = [_m("Asha", "Math", 30, 100, ts=1), _m("Asha", "Math", 95, 100, ts=2),
                 _m("Asha", "Science", 40, 100, ts=1)]
        note = weak_subject_notes(marks)["notes"][0]
        self.assertEqual(note["weakest"], "Science")

    def test_empty(self):
        self.assertFalse(weak_subject_notes([])["ok"])


class MarksSuiteTests(unittest.TestCase):
    def test_add_validate_list(self):
        suite = WorkspaceSuite(":memory:")
        self.addCleanup(suite.close)
        suite.mark_add("Asha", "Math", 80, 100, exam="Midterm")
        self.assertEqual(suite.marks_list()[0]["exam"], "Midterm")
        self.assertEqual(len(suite.marks_list(student="Asha")), 1)
        self.assertEqual(suite.marks_list(student="Ravi"), [])
        with self.assertRaises(ValueError):
            suite.mark_add("Asha", "Math", 120, 100)
        with self.assertRaises(ValueError):
            suite.mark_add("", "Math", 50, 100)


if __name__ == "__main__":
    unittest.main()
