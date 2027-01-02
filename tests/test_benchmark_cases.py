import unittest
from unittest.mock import patch

from scripts import check_benchmark_100 as bench


class CaseCoverage(unittest.TestCase):
    def test_frozen_ids_have_one_runner(self):
        self.assertFalse(bench.CASES.keys() & bench._PROBES.keys())
        self.assertEqual(bench.CASES.keys() | bench._PROBES.keys(), {f"{i:03}" for i in range(1,101)})
        self.assertEqual(len(set(bench.CASES.values())), 77)

    def test_skip_or_failed_assertion_never_passes(self):
        for exc, expected in [(unittest.SkipTest("dependency"),"untested"), (AssertionError(),"failed")]:
            def problem():
                raise exc
            test = unittest.FunctionTestCase(problem)
            with patch.object(unittest.defaultTestLoader,"loadTestsFromName",return_value=test):
                self.assertEqual(bench._case("004")[0], expected)

    def test_repeats_never_double_count(self):
        report = bench._summarize([dict(outcome="verified",ms=1)])
        rows = [dict(reference="leon",case="A",zeno=True,other=False,repeat=i) for i in (1,2)]
        bench.include_trials(report, rows)
        self.assertEqual(report["competitors"]["leon"]["attempted"],1)
        self.assertEqual(report["competitors"]["leon"]["verified"],0)
        self.assertEqual(report["competitors"]["leon"]["zeno_verified"],1)
        self.assertEqual(report["competitors"]["torvis"]["status"],"not_run")
        rows[-1]["other"] = True
        bench.include_trials(report, rows)
        self.assertEqual(report["competitors"]["leon"]["inconclusive"],1)
        self.assertIsNone(report["competitors"]["leon"]["verified"])
        self.assertEqual(report["total"],1)
        bench.include_trials(report, [dict(reference="torvis",repeat=1,blocked="FileNotFoundError")])
        self.assertEqual(report["competitors"]["torvis"]["status"],"incomplete")
        self.assertIsNone(report["competitors"]["torvis"]["verified"])
