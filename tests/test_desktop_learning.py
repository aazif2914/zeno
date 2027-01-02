import unittest
from unittest.mock import ANY, patch

from tests import test_operator_foundation as support
from zeno import desktop_tasks as tasks
from zeno.memory import Memory


class LocalCase(unittest.TestCase):
    def setUp(self):
        self.fx = support.Foundation("test_dashboard_real_entry")
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        self.ask = self.fx.ask
        self.m = self.fx.memory
        self.approve = self.fx.brain._decide_action


class Desktop(LocalCase):
    command = "In Sample, press Prepare and verify Ready, then press Finalize and verify Completed"

    def test_limits(self):
        self.assertEqual(len(tasks.parse(self.command + ", then press A and verify B"*4)[1]),6)
        with self.assertRaises(ValueError):
            tasks.parse(self.command + ", then press A and verify B"*5)

    @patch.object(tasks, "_step")
    def test_resume(self, step):
        step.side_effect = [("win","first"), True, ValueError("missing"), ("win","second"),
                            ("win","second"), True, ("win","first"), ("other","first")]
        aid = self.ask(self.command,channel="voice")["approval_id"]
        self.assertEqual(self.approve(aid,True).status,"partial")
        req = f"Resume desktop task {aid} with "
        good = self.ask(req+"Finish",channel="dashboard")["approval_id"]
        stale = self.ask(req+"Skip",channel="voice")["approval_id"]
        self.assertEqual(self.approve(good,True).status,"done")
        step.assert_called_with("Sample","Finish","Completed","win","second","Ready",authorized=ANY)
        self.assertEqual(self.approve(stale,True).status,"failed")
        key = tasks._scope("win","Sample","Ready",["Finalize","Completed"])
        reopened = Memory(self.fx.path)
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.desktop_lesson(key),"Finish")
        aid = self.ask(self.command,channel="dashboard")["approval_id"]
        self.assertIn("Saved correction", self.m.get_approval(aid)["detail"])
        other = self.ask(self.command,channel="dashboard")["approval_id"]
        self.assertNotIn("Saved correction", self.m.get_approval(other)["detail"])
        self.ask("Forget desktop corrections",channel="voice")
        self.assertIsNone(reopened.desktop_lesson(key))
        self.fx.model.assert_not_called()

    @patch.object(tasks, "_step")
    def test_replace_stale_lesson(self, step):
        key = tasks._scope("win","Sample","Ready",["Finalize","Completed"])
        self.m.desktop_lesson(key,"Finish")
        step.side_effect = [("win","first"), True, ValueError("gone"), ("win","next"), True]
        aid = self.ask(self.command,channel="voice")["approval_id"]
        self.approve(aid,True)
        expired = dict(window="Sample",identity="win",rid="next",parent=aid,expires=0,
                       steps=[["Complete","Completed"]])
        self.assertEqual(tasks.execute(self.m,expired).status,"failed")
        new = self.ask(f"Resume desktop task {aid} with Complete",channel="voice")
        self.assertEqual(self.approve(new["approval_id"],True).status,"done")
        self.assertEqual(self.m.desktop_lesson(key),"Complete")

    @patch.object(tasks, "_step")
    def test_uncertain_never_resumed(self, step):
        step.side_effect = [("win","first"), RuntimeError()]
        aid = self.ask(self.command,channel="voice")["approval_id"]
        self.assertEqual(self.approve(aid,True).status,"partial")
        self.assertEqual(self.ask(f"Resume desktop task {aid}",channel="voice")["status"],"clarify")
        self.assertEqual(step.call_count,2)
