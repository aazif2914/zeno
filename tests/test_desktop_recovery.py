"""Regression cases for a changing window and durable step boundaries."""

import io
import subprocess
import sys
from unittest.mock import Mock, patch

from tests.test_desktop_learning import LocalCase
from zeno import desktop_tasks as tasks
from zeno.brain import Brain
from zeno.conversation import run_turn
from zeno.memory import Memory

COMMAND = "In Sample, press Prepare and verify Ready, then press Finalize and verify Completed"


class PressGate(LocalCase):
    def test_second_check_sees_pause(self):
        replies = io.StringIO()
        self.enterContext(patch.object(tasks.sys, "platform", "win32"))
        self.enterContext(patch.dict("os.environ", {"SystemRoot": "C:/Windows"}))
        self.enterContext(patch.object(tasks.config, "hidden_subprocess_kwargs", return_value={}))
        launcher = self.enterContext(patch.object(tasks.subprocess, "Popen"))
        child = launcher.return_value.__enter__.return_value
        child.stdin = replies
        child.stdout = io.StringIO("permission\npermission\n")
        child.returncode = 18
        allow = Mock(side_effect=[True, False])
        with self.assertRaisesRegex(ValueError, "Paused"):
            tasks._step("Sample", "Finalize", "Completed", "win", authorized=allow)
        self.assertEqual(replies.getvalue(), "continue\nstop\n")


class Recovery(LocalCase):
    def setUp(self):
        super().setUp()
        self.window = "original"
        self.clicks = []
        self.interruption = None
        self.enterContext(patch.object(tasks, "_step", side_effect=self.step))

    def step(self, window, button, expected, identity="", rid="", previous="", **kw):
        if not identity:
            return self.window, button
        if self.interruption and button == "Finalize":
            raise self.interruption
        if identity != self.window:
            raise ValueError("The window changed.")
        if previous:
            self.assertEqual(previous, "Ready")
        if not kw["authorized"]():
            raise ValueError("Paused")
        self.clicks.append(button)
        return True

    def reopen(self):
        self.m.close()
        self.m = Memory(self.fx.path)
        self.addCleanup(self.m.close)
        brain = Brain(self.m)
        brain.voice_on = False
        self.ask = lambda line, channel="text": run_turn(brain, line, channel)
        self.approve = brain._decide_action

    def test_clean_denied_and_repeated(self):
        denied = self.ask(COMMAND)["approval_id"]
        self.assertEqual(self.approve(denied, False).status, "denied")
        self.assertEqual(self.clicks, [])
        aid = self.ask(COMMAND, channel="voice")["approval_id"]
        self.assertEqual(self.approve(aid, True).status, "done")
        self.assertEqual(self.approve(aid, True).status, "failed")
        self.assertEqual(self.clicks, ["Prepare", "Finalize"])

    def test_dialog_then_replacement_and_rename(self):
        aid = self.ask(COMMAND)["approval_id"]
        self.interruption = ValueError("Blocked by dialog")
        self.assertEqual(self.approve(aid, True).status, "partial")
        self.assertEqual(self.clicks, ["Prepare"])
        self.reopen()
        self.assertIn("Ready", self.m.approval_result(aid)["output"])
        self.window = "replacement"
        self.assertEqual(self.ask(f"Resume desktop task {aid}")["status"], "clarify")
        self.window = "original"
        self.interruption = None
        new = self.ask(f"Resume desktop task {aid} with Finish")["approval_id"]
        self.assertEqual(self.clicks, ["Prepare"])
        self.assertEqual(self.approve(new, True).status, "done")
        self.assertEqual(self.clicks, ["Prepare", "Finish"])

    def test_crash_after_verified_step_requires_new_review(self):
        aid = self.ask(COMMAND, channel="voice")["approval_id"]
        script = """import os,sys
from pathlib import Path
from zeno.memory import Memory
m=Memory(Path(sys.argv[1]))
aid=int(sys.argv[2])
assert m.decide(aid,True)
assert m.claim_approval(aid)
m.desktop_checkpoint(aid,1,'verified')
os._exit(23)
"""
        child = subprocess.run(
            [sys.executable, "-B", "-c", script, str(self.fx.path), str(aid)],
            capture_output=True,
            timeout=30,
        )
        self.assertEqual(child.returncode, 23, child.stderr)
        self.reopen()
        self.assertEqual(self.m.get_approval(aid)["status"], "partial")
        self.assertIn("Ready", self.m.approval_result(aid)["output"])
        review = self.ask(f"Resume desktop task {aid}")["approval_id"]
        self.assertNotEqual(aid, review)
        self.assertEqual(self.clicks, [])
        self.assertEqual(self.approve(review, True).status, "done")
        self.assertEqual(self.clicks, ["Finalize"])
        self.assertIsNone(self.m.desktop_resume(aid))

    def test_live_owner_and_uncertain_outcome(self):
        aid = self.ask(COMMAND)["approval_id"]
        self.m.decide(aid, True)
        self.m.claim_approval(aid)
        self.m.desktop_checkpoint(aid, 1, "uncertain")
        other = Memory(self.fx.path)
        self.addCleanup(other.close)
        other.pending_approvals()
        self.assertEqual(other.get_approval(aid)["status"], "executing")
        self.reopen()
        self.assertEqual(self.m.get_approval(aid)["status"], "partial")
        self.assertIsNone(self.m.desktop_resume(aid))
        self.assertEqual(self.ask(f"Resume desktop task {aid}")["status"], "clarify")
        self.assertEqual(self.clicks, [])

    def test_replaced_target_and_wrong_workspace_do_not_receive_clicks(self):
        aid = self.ask(COMMAND)["approval_id"]
        self.window = "new-process-same-title"
        self.assertEqual(self.approve(aid, True).status, "failed")
        self.assertEqual(self.clicks, [])
        self.window = "original"
        other = Memory(self.fx.path, workspace_slug="other")
        self.addCleanup(other.close)
        brain = Brain(other)
        self.assertEqual(
            run_turn(brain, f"Resume desktop task {aid}", "text")["status"], "clarify"
        )
        next_id = self.ask(COMMAND)["approval_id"]
        self.assertEqual(brain._decide_action(next_id, True).status, "failed")
        self.assertEqual(self.clicks, [])

    def test_no_resume_after_last_press_without_receipt(self):
        aid = self.ask(COMMAND)["approval_id"]
        self.m.decide(aid, True)
        self.m.claim_approval(aid)
        self.m.desktop_checkpoint(aid, 2, "verified")
        self.reopen()
        self.assertEqual(self.m.get_approval(aid)["status"], "partial")
        self.assertIsNone(self.m.desktop_resume(aid))
        self.assertEqual(self.clicks, [])
