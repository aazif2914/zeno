"""Tests for ZenO's lightweight Trigger -> Steps -> Action Flow Engine."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from zeno import agents, flows, pc_cleaner, summarizer
from zeno.actions import ActionResult


class TestFlowEngine(unittest.TestCase):
    def test_pending_command_does_not_complete_or_execute_later_steps(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            flows.save_flow({
                "id": "approval-check", "name": "Approval check",
                "steps": [
                    {"type": "command", "command": "request a draft"},
                    {"type": "command", "command": "run the next step"},
                ],
            }, data_dir=directory)
            run_command = MagicMock(return_value=ActionResult("Approval #12 required.", "waiting_approval", 12))
            result = flows.run_flow("approval-check", data_dir=directory, command_fn=run_command)
            self.assertEqual(result["status"], "waiting_approval")
            self.assertEqual(result["approval_id"], 12)
            self.assertFalse(result["ok"])
            run_command.assert_called_once_with("request a draft")
            self.assertNotIn("Verify [OK]", result["text"])

    def test_save_list_delete_and_approval_detection(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            local = flows.save_flow(
                {
                    "id": "daily-check",
                    "name": "Daily Check",
                    "steps": [{"type": "command", "command": "followup"}],
                },
                data_dir=d,
            )
            self.assertTrue(local["ok"])
            self.assertFalse(local["flow"]["requires_approval"])

            ext = flows.save_flow(
                {
                    "id": "slack-hook",
                    "name": "Slack Webhook",
                    "steps": [
                        {"type": "command", "command": "followup"},
                        {"type": "http_request", "method": "POST", "url": "https://example.com/hook"},
                    ],
                },
                data_dir=d,
            )
            self.assertTrue(ext["flow"]["requires_approval"])
            self.assertEqual(len(flows.list_flows(data_dir=d)["flows"]), 2)
            self.assertEqual(agents.agent_for_command("flow run daily-check"), "operator")
            self.assertTrue(flows.delete_flow("daily-check", data_dir=d)["ok"])
            self.assertEqual(len(flows.list_flows(data_dir=d)["flows"]), 1)

    def test_variable_substitution_and_conditional_stop(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            flows.add_starter_template("overdue-followup-alert", data_dir=d)

            # Condition not met -> stops cleanly after step 2
            res_stop = flows.run_flow(
                "overdue-followup-alert",
                data_dir=d,
                command_fn=lambda _cmd: "All deals clear.",
            )
            self.assertTrue(res_stop["ok"])
            self.assertTrue(res_stop["stopped_early"])
            self.assertEqual(len(res_stop["steps"]), 2)

            # Condition met -> executes step 3 with {{step_1}}
            res_hit = flows.run_flow(
                "overdue-followup-alert",
                data_dir=d,
                command_fn=lambda _cmd: "1 overdue deal: Acme Corp",
            )
            self.assertTrue(res_hit["ok"])
            self.assertFalse(res_hit["stopped_early"])
            self.assertIn("Acme Corp", res_hit["steps"][2]["output"])

    def test_http_ssrf_block_and_retry_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            flows.save_flow(
                {
                    "id": "ssrf-test",
                    "name": "SSRF Test",
                    "steps": [{"type": "http_request", "method": "POST", "url": "http://127.0.0.1:9999/hook"}],
                },
                data_dir=d,
            )
            res = flows.run_flow("ssrf-test", data_dir=d)
            self.assertFalse(res["ok"])
            self.assertIn("Blocked URL", res["text"])

            flows.save_flow(
                {
                    "id": "retry-test",
                    "name": "Retry Test",
                    "steps": [{"type": "http_request", "method": "POST", "url": "https://example.com/hook", "retries": 1}],
                },
                data_dir=d,
            )
            fail_resp = MagicMock(status_code=503, text="busy")
            ok_resp = MagicMock(status_code=200, text="accepted")
            with patch.object(flows, "is_safe_public_url", return_value=(True, "")):
                res_ok = flows.run_flow(
                    "retry-test",
                    user_input="ping",
                    data_dir=d,
                    http_fn=MagicMock(side_effect=[fail_resp, ok_resp]),
                )
            self.assertTrue(res_ok["ok"])
            self.assertIn("HTTP 200", res_ok["text"])
            self.assertIn("Pipeline:", res_ok["text"])


class TestCleanerAndSummarizer(unittest.TestCase):
    def test_scan_and_clean_stale_temp_files_only(self):
        import os
        import time

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            old_file = root / "old.tmp"
            new_file = root / "new.tmp"
            old_file.write_text("stale data", encoding="utf-8")
            new_file.write_text("fresh data", encoding="utf-8")
            old_ts = time.time() - 48 * 3600
            os.utime(old_file, (old_ts, old_ts))

            preview = pc_cleaner.scan_temp_cache(roots=[root], min_age_hours=24)
            self.assertEqual(preview["files"], 1)
            self.assertTrue(old_file.exists())

            cleaned = pc_cleaner.clean_temp_cache(roots=[root], min_age_hours=24)
            self.assertEqual(cleaned["deleted"], 1)
            self.assertFalse(old_file.exists())
            self.assertTrue(new_file.exists())

    def test_summarizer_text_and_ssrf_block(self):
        sample = (
            "ZenO runs locally on Windows and Linux without forcing Docker or subscriptions. "
            "Users keep full control over approvals before any email, call, or webhook fires. "
            "The new flow engine chains commands, HTTP webhooks, and conditional gates cleanly. "
            "Second Brain stores structured rules and recalls them silently during replies."
        )
        res = summarizer.summarize(sample)
        self.assertTrue(res["ok"])
        self.assertEqual(len(res["bullets"]), 3)
        blocked = summarizer.summarize("http://127.0.0.1:8000/secret")
        self.assertFalse(blocked["ok"])
        self.assertIn("Blocked", blocked["text"])


if __name__ == "__main__":
    unittest.main()
