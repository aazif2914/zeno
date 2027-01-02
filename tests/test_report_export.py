"""Offline goal, approval and report evidence checks."""
import json
import os
import time
import unittest
from unittest.mock import patch

from tests import test_operator_foundation as foundation
from zeno import desktop_tasks, report_export

GOAL = "Export the current report and tell me where it was saved."


class ReportExport(unittest.TestCase):
    def setUp(self):
        self.fx = foundation.Foundation("test_real_phrasings_without_model")
        self.addCleanup(self.fx.doCleanups)
        self.fx.setUp()
        # Windows TEMP can use an 8.3 alias. Receipts show the resolved workspace.
        self.report = self.fx.path.parent.resolve() / "reports" / "report.md"
        self.report.parent.mkdir()
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("Network")))
        self.step = self.enterContext(patch.object(desktop_tasks, "_step", side_effect=self.invoke))
        self.presses = []
        self.output = b"# Local report\nBatch 42"

    def invoke(self, window, button, label, identity="", *args, **kw):
        if not identity:
            return ["window", "control", "Batch 42"]
        self.assertTrue(kw["authorized"]())
        self.presses.append(button)
        self.assertEqual(kw["export"]["job"], "Batch 42")
        if button in ("Resume", "Export report") and self.output is not None:
            self.report.write_bytes(self.output)
        return True

    def test_goal(self):
        turn = self.fx.ask(GOAL)
        self.fx.model.assert_not_called()
        self.assertEqual(turn["status"], "waiting_approval", turn["reply"])
        self.assertIn(str(self.report), turn["reply"])
        self.assertIn("Batch 42", turn["reply"])
        self.assertFalse(self.report.exists())
        self.assertEqual(self.presses, [])
        answer = self.fx.brain._decide_action(turn["approval_id"], True)
        self.assertEqual(answer.status, "done", answer)
        self.assertIn(str(self.report), answer)
        self.assertEqual(self.report.read_text(), "# Local report\nBatch 42")
        self.assertEqual(self.presses, ["Check service", "Refresh descriptor", "Resume", "Check status"])
        self.assertIn("Reopened", self.fx.memory.approval_result(turn["approval_id"])["output"])
        self.assertEqual(self.fx.brain._decide_action(turn["approval_id"], True).status, "failed")
        self.assertEqual(len(self.presses), 4)
        again = self.fx.ask("Export my report")
        self.assertEqual(again["status"], "clarify")
        self.assertIn("already contains", again["reply"])

    def propose(self):
        turn = self.fx.ask("Hey Zeno, export my report", channel="voice")
        self.assertEqual(turn["status"], "waiting_approval", turn["reply"])
        self.assertTrue(turn["private_result"])
        return turn["approval_id"]

    def test_denial_deduplication_and_pause(self):
        aid = self.propose()
        self.assertEqual(self.propose(), aid)
        self.fx.memory.pause_automation(True)
        self.assertEqual(self.fx.brain._decide_action(aid, True).status, "failed")
        self.assertEqual(self.fx.brain._decide_action(aid, False).status, "denied")
        self.assertFalse(self.report.exists())
        self.assertFalse(self.presses)
        self.fx.model.assert_not_called()

    def test_preview_and_unavailable_exporter(self):
        turn = self.fx.ask("Preview export my report")
        self.assertIn("No actions taken", turn["reply"])
        self.step.assert_not_called()
        self.step.side_effect = ValueError("wrong target")
        turn = self.fx.ask(GOAL)
        self.assertEqual(turn["status"], "clarify")
        self.assertIn("Local Exporter", turn["reply"])
        self.fx.model.assert_not_called()

    def test_wrong_missing_unchanged_and_malformed_are_partial(self):
        for content in (None, b"# Local report\nBatch 420", b"# Local report\nWrong\nBatch 42",
                        b"# Other\nBatch 42", b"\xff", b"", b"a"*1_048_577):
            with self.subTest(length=len(content) if content else None):
                self.report.unlink(missing_ok=True)
                self.output = content
                aid = self.propose()
                result = self.fx.brain._decide_action(aid, True)
                self.assertEqual(result.status, "partial", result)
                self.assertIn("couldn't verify", result)
                self.assertIn("4/4 verified.", result)
                self.assertIn("Last verified: “Report ready”.", result)
                self.assertIn("Verification time: not verified.", result)
                self.assertIn("File existence alone does not verify completion. Do not replay.", result)
                self.assertIsNone(self.fx.memory.desktop_resume(aid))
        self.report.write_text("# Local report\nBatch 41")
        self.output = None
        result = self.fx.brain._decide_action(self.propose(), True)
        self.assertEqual(result.status, "partial")
        self.assertTrue(self.report.read_text().endswith("41"))

    def test_file_appears_after_approval_before_write(self):
        def changed(*args, **kwargs):
            if args[1] == "Resume":
                self.report.write_bytes(b"owner file")
                if not kwargs["authorized"]():
                    raise ValueError("Stopped")
            return self.invoke(*args, **kwargs)
        self.step.side_effect = changed
        aid = self.propose()
        result = self.fx.brain._decide_action(aid, True)
        self.assertEqual(result.status, "partial")
        self.assertNotIn("resume desktop", result)
        self.assertEqual(self.report.read_bytes(), b"owner file")
        self.assertEqual(self.presses, ["Check service", "Refresh descriptor"])
        self.assertIsNone(self.fx.memory.desktop_resume(aid))
        self.assertEqual(self.fx.ask(f"Resume desktop task {aid}")["status"], "clarify")

    def test_unrelated_file_and_link_refused(self):
        self.report.write_text("# Private\nOwner")
        self.assertEqual(self.fx.ask(GOAL)["status"], "clarify")
        self.report.write_bytes(b"# Local report\nBatch 41")
        os.link(self.report, self.report.with_name("copy.md"))
        self.assertEqual(self.fx.ask(GOAL)["status"], "clarify")
        self.step.assert_not_called()

    def test_changed_file_or_work_area_and_expiry(self):
        aid = self.propose()
        self.report.write_bytes(b"# Local report\nAnother")
        self.assertEqual(self.fx.brain._decide_action(aid, True).status, "failed")
        self.assertEqual(self.report.read_bytes(), b"# Local report\nAnother")
        aid = self.propose()
        plan = json.loads(self.fx.memory.get_approval(aid)["payload"])
        self.assertEqual(desktop_tasks.execute(self.fx.memory, plan, aid).status, "failed")
        with patch("zeno.desktop_tasks.time.time", return_value=time.time()+180):
            expired = self.fx.brain._decide_action(aid, True)
        self.assertEqual(expired.status, "failed")
        self.assertIn("expired", expired)
        for field, value in (("workspace", "other"), ("steps", [["Something", "Else"]]),
                             ("export", dict(plan["export"], path="../report.md"))):
            with self.subTest(field=field):
                aid = self.propose()
                row = self.fx.memory.get_approval(aid)
                changed = json.loads(row["payload"])
                changed[field] = value
                with self.fx.memory.conn:
                    self.fx.memory.conn.execute("UPDATE approvals SET payload=? WHERE id=?", (json.dumps(changed), aid))
                failed = self.fx.brain._decide_action(aid, True)
                self.assertEqual(failed.status, "failed")
                self.assertIn("Workspace changed" if field == "workspace" else "approved plan is invalid", failed)
        self.assertFalse(self.presses)

    def test_changed_job_with_same_size_and_timestamp(self):
        self.report.write_bytes(b"# Local report\nBatch 41")
        original = self.report.stat()
        aid = self.propose()
        self.report.write_bytes(b"# Local report\nBatch 43")
        os.utime(self.report, ns=(original.st_atime_ns, original.st_mtime_ns))
        self.assertEqual(self.report.stat().st_mtime_ns, original.st_mtime_ns)
        self.assertEqual(self.fx.brain._decide_action(aid, True).status, "failed")
        self.assertEqual(self.report.read_bytes(), b"# Local report\nBatch 43")
        self.assertFalse(self.presses)

    def test_replaced_folder_invalidates_review(self):
        aid = self.propose()
        self.report.parent.rename(self.report.parent.with_name("old"))
        self.report.parent.mkdir()
        self.assertEqual(self.fx.brain._decide_action(aid, True).status, "failed")
        self.assertFalse(self.presses)

    def test_version_two_only_after_positive_identification(self):
        def direct(*args, **kwargs):
            if kwargs["export"]["version"] == "Exporter-1":
                raise desktop_tasks.DirectExportLayout()
            return self.invoke(*args, **kwargs)
        self.step.side_effect = direct
        aid = self.propose()
        self.assertEqual(self.fx.brain._decide_action(aid, True).status, "done")
        self.assertEqual(self.presses, ["Export report"])
        self.assertEqual(self.report.read_bytes(), self.output)

    def test_request_is_bounded(self):
        self.assertTrue(report_export.requested("Could you please export my current report?"))
        for text in ("export my report to D:/test.md", "export my report and send it", "export my sales report"):
            self.assertFalse(report_export.requested(text))

    def test_post_write_crash_shows_full_receipt_without_replay(self):
        import subprocess
        import sys
        from zeno.memory import Memory

        aid = self.propose()
        self.report.unlink(missing_ok=True)
        # Insert second pending export before closing fixture DB
        with self.fx.memory.conn:
            old_row = self.fx.memory.get_approval(aid)
            early_aid = self.fx.memory.conn.execute(
                "INSERT INTO approvals(kind,detail,payload,status,created_at) VALUES(?,?,?,'pending',?)",
                (old_row["kind"], old_row["detail"], old_row["payload"], time.time()),
            ).lastrowid
        script = """import os, sys
from pathlib import Path
from zeno.memory import Memory
m = Memory(Path(sys.argv[1]))
aid = int(sys.argv[2])
report = Path(sys.argv[3])
assert m.decide(aid, True)
assert m.claim_approval(aid)
m.desktop_checkpoint(aid, 2, 'verified')
report.write_bytes(b'# Local report\\nBatch 42')
m.desktop_checkpoint(aid, 2, 'uncertain')
os._exit(23)
"""
        child = subprocess.run(
            [sys.executable, "-B", "-c", script, str(self.fx.path), str(aid), str(self.report)],
            capture_output=True, timeout=30,
        )
        self.assertEqual(child.returncode, 23, child.stderr)
        self.fx.memory.close()
        fresh = Memory(self.fx.path)
        self.addCleanup(fresh.close)
        fresh.pending_approvals()
        row = fresh.get_approval(aid)
        self.assertEqual(row["status"], "partial")
        out = fresh.approval_result(aid)["output"]
        self.assertIn("Interrupted export for Batch 42 · 2/4 verified.", out)
        self.assertIn("Last verified: “Refreshed”.", out)
        self.assertIn(f"Remaining: Resume, Check status; reopen and verify {self.report}.", out)
        self.assertIn(f"Expected file: {self.report}.", out)
        self.assertIn("Verification time: not verified.", out)
        self.assertIn("File existence alone does not verify completion. Do not replay.", out)
        self.assertNotIn("resume desktop", out.lower())
        self.assertIsNone(fresh.desktop_resume(aid))
        self.assertEqual(
            next(r["output"] for r in fresh.desktop_receipts() if r["id"] == aid), out
        )

        # Crash right after claim_approval BEFORE first desktop_checkpoint row
        early_script = """import os, sys
from pathlib import Path
from zeno.memory import Memory
m = Memory(Path(sys.argv[1]))
aid = int(sys.argv[2])
assert m.decide(aid, True)
assert m.claim_approval(aid)
os._exit(24)
"""
        child2 = subprocess.run(
            [sys.executable, "-B", "-c", early_script, str(self.fx.path), str(early_aid)],
            capture_output=True, timeout=30,
        )
        self.assertEqual(child2.returncode, 24, child2.stderr)
        fresh.pending_approvals()
        early_out = fresh.approval_result(early_aid)["output"]
        self.assertIn("Interrupted export for Batch 42 · 0/4 verified.", early_out)
        self.assertIn("Last verified: none.", early_out)
        self.assertIn(f"Remaining: Check service, Refresh descriptor, Resume, Check status; reopen and verify {self.report}.", early_out)
        self.assertIn(f"Expected file: {self.report}.", early_out)
        self.assertIn("Verification time: not verified.", early_out)
        self.assertIn("Do not replay.", early_out)
        self.assertEqual(fresh.get_approval(early_aid)["status"], "partial")

        # Non-export desktop_sequence timeout recovery stays unchanged
        with fresh.conn:
            non_exp = fresh.conn.execute(
                "INSERT INTO approvals(kind,detail,payload,status,created_at) VALUES('desktop_sequence','d',?,'executing',?)",
                (json.dumps({"steps": [["Prepare", "Ready"], ["Finish", "Done"]]}), time.time() - 300),
            ).lastrowid
            fresh.conn.execute("INSERT INTO desktop_progress VALUES(?,1,'verified')", (non_exp,))
        fresh.recover_desktop_tasks()
        self.assertEqual(
            fresh.approval_result(non_exp)["output"],
            "Interrupted desktop task. Check the window before retrying.",
        )
        self.assertEqual(
            fresh.conn.execute("SELECT state FROM desktop_progress WHERE approval_id=?", (non_exp,)).fetchone()[0],
            "verified",
        )

    def test_executing_timeout_and_failure_modes_produce_full_export_receipts(self):
        self.addCleanup(self.fx.memory.pause_automation, False)
        # 1. Timeout recovery (>240s stuck executing)
        aid = self.propose()
        self.fx.memory.decide(aid, True)
        self.fx.memory.claim_approval(aid)
        self.fx.memory.desktop_checkpoint(aid, 4, "verified")
        self.report.write_bytes(b"# Local report\nBatch 42")
        with self.fx.memory.conn:
            self.fx.memory.conn.execute(
                "UPDATE approvals SET created_at=? WHERE id=?", (time.time() - 300, aid)
            )
            self.fx.memory.conn.execute("DELETE FROM tool_owners WHERE approval_id=?", (aid,))
        self.fx.memory.recover_desktop_tasks()
        out = self.fx.memory.approval_result(aid)["output"]
        self.assertEqual(self.fx.memory.get_approval(aid)["status"], "partial")
        self.assertIn("Interrupted export for Batch 42 · 4/4 verified.", out)
        self.assertIn("Last verified: “Report ready”.", out)
        self.assertIn(f"Remaining: Reopen and verify {self.report}.", out)
        self.assertIn("Verification time: not verified.", out)
        self.assertIn("File existence alone does not verify completion. Do not replay.", out)
        self.assertNotIn("resume desktop", out.lower())
        self.assertIsNone(self.fx.memory.desktop_resume(aid))

        # 2. Timeout / blocked / ambiguous / account change / authorized()==False cancellation mid-run
        self.report.unlink(missing_ok=True)
        for label, exc_or_pause in (
            ("timeout", RuntimeError("No confirmed change.")),
            ("blocked", ValueError("This window is blocked. Check for an open dialog.")),
            ("ambiguous", ValueError("I need exactly one visible, enabled button with that label.")),
            ("account", ValueError("I need one matching “Account: name” label.")),
            ("pause_pre_step", "pause_pre_step"),
        ):
            with self.subTest(case=label):
                self.presses.clear()
                def fail_at_resume(*args, _kind=exc_or_pause, **kw):
                    if _kind == "pause_pre_step" and args[1] == "Refresh descriptor":
                        self.invoke(*args, **kw)
                        self.fx.memory.pause_automation(True)
                        return True
                    if args[1] == "Resume":
                        raise _kind
                    return self.invoke(*args, **kw)
                self.fx.memory.pause_automation(False)
                self.report.unlink(missing_ok=True)
                self.step.side_effect = fail_at_resume
                cur = self.propose()
                res = self.fx.brain._decide_action(cur, True)
                self.assertEqual(res.status, "partial", (label, res))
                self.assertEqual(self.presses, ["Check service", "Refresh descriptor"])
                self.assertIn("Interrupted export for Batch 42 · 2/4 verified.", res)
                self.assertIn("Last verified: “Refreshed”.", res)
                self.assertIn(f"Remaining: Resume, Check status; reopen and verify {self.report}.", res)
                self.assertIn("Verification time: not verified.", res)
                self.assertIn("File existence alone does not verify completion. Do not replay.", res)
                self.assertNotIn("resume desktop", res.lower())
                self.assertEqual(self.fx.memory.approval_result(cur)["output"], str(res))
                self.assertIsNone(self.fx.memory.desktop_resume(cur))
                if label == "timeout":
                    self.assertIn("Timed out or lost confirmation", res)
                elif label == "pause_pre_step":
                    self.assertIn("Paused, expired or changed before press.", res)
                else:
                    self.assertIn("Stopped before “Resume”.", res)
                self.assertIn(f"Expected file: {self.report}.", res)

        # 3. Malformed inputs to interruption_receipt() never crash and mask secrets across every field
        malformed = report_export.interruption_receipt(
            {
                "export": {"job": "api_key=sk-jobsecret123456", "path": "p api_key=sk-pathsecret12345"},
                "steps": ["ab", [123, "ok"], ["Btn", "api_key=sk-lastsecret12345"], ["api_key=sk-remsecret123456", "Done"]],
            },
            3, reason="api_key=sk-reasonsecret123", verified_at="   ",
        )
        self.assertIn("3/4 verified.", malformed)
        self.assertIn("Verification time: not verified.", malformed)
        for leak in ("sk-jobsecret123456", "sk-pathsecret12345", "sk-lastsecret12345", "sk-remsecret123456", "sk-reasonsecret123"):
            self.assertNotIn(leak, malformed)
        self.assertIn("0/0 verified.", report_export.interruption_receipt("bad-plan", True))
        self.assertIn("Last verified: unknown.", report_export.interruption_receipt({"steps": ["ab"]}, 1))
        self.assertIn(
            "Inspect remaining step(s);",
            report_export.interruption_receipt({"steps": ["ab", [123, "ok"]]}, 0),
        )
