import unittest

from zeno.substitutes import plan_substitutes
from zeno.suites import WorkspaceSuite


def _rows():
    return [
        {"teacher": "Rao", "day": "mon", "period": 1, "klass": "8A"},
        {"teacher": "Rao", "day": "mon", "period": 3, "klass": "9B"},
        {"teacher": "Sharma", "day": "mon", "period": 1, "klass": "7C"},
        {"teacher": "Iyer", "day": "mon", "period": 2, "klass": "10A"},
        {"teacher": "Sharma", "day": "tue", "period": 1, "klass": "7C"},
    ]


class PlannerTests(unittest.TestCase):
    def test_uncovered_and_cover(self):
        res = plan_substitutes([" Rao "], _rows(), day="mon")
        self.assertTrue(res["ok"])
        self.assertEqual(res["uncovered"], 2)
        plans = {p["period"]: p for p in res["plans"]}
        self.assertEqual(plans[1]["cover"], "Iyer")  # Sharma busy P1
        self.assertEqual(plans[3]["cover"] in ("Sharma", "Iyer"), True)
        self.assertEqual(res["without_cover"], 0)

    def test_no_free_teacher(self):
        rows = [
            {"teacher": "Rao", "day": "mon", "period": 1, "klass": "8A"},
            {"teacher": "Sharma", "day": "mon", "period": 1, "klass": "7C"},
        ]
        res = plan_substitutes(["Rao"], rows, day="mon")
        self.assertEqual(res["plans"][0]["cover"], "")
        self.assertEqual(res["without_cover"], 1)
        self.assertIn("NO FREE TEACHER", res["text"])

    def test_load_balancing(self):
        rows = [
            {"teacher": "Rao", "day": "mon", "period": 1, "klass": "8A"},
            {"teacher": "Rao", "day": "mon", "period": 2, "klass": "8B"},
            {"teacher": "A", "day": "mon", "period": 5, "klass": "x"},
            {"teacher": "B", "day": "mon", "period": 6, "klass": "y"},
        ]
        res = plan_substitutes(["Rao"], rows, day="mon")
        self.assertEqual([p["cover"] for p in res["plans"]], ["A", "B"])

    def test_empty_day(self):
        self.assertFalse(plan_substitutes(["Rao"], _rows(), day="sat")["ok"])


class TimetableSuiteTests(unittest.TestCase):
    def test_upsert_and_list(self):
        suite = WorkspaceSuite(":memory:")
        self.addCleanup(suite.close)
        suite.timetable_add("Rao", "Monday", 1, "8A")
        suite.timetable_add("Rao", "mon", 1, "8B")  # same slot -> class updated
        rows = suite.timetable_list()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["klass"], "8B")
        with self.assertRaises(ValueError):
            suite.timetable_add("X", "funday", 1)
        with self.assertRaises(ValueError):
            suite.timetable_add("X", "mon", 99)


if __name__ == "__main__":
    unittest.main()
