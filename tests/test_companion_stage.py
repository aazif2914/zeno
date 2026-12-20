"""Offline checks for natural commands, routing telemetry and fact priority."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from zeno import config, workstation
from zeno.brain import Brain
from zeno.chat_tools import CHAT_TOOLS, execute_tool_call
from zeno.conversation import run_turn
from zeno.memory import Memory
from zeno.providers import router, opencode_local, opencode_service
from zeno.providers.base import ProviderError, report_model
from zeno.tool_bridge import ToolMenu, proposal_prompt, proposal_result


class CompanionStageTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.enterContext(patch.object(config, "CONFIG_DIR", self.root))
        self.enterContext(patch.object(workstation, "REMINDERS_FILE", self.root / "reminders.json"))
        self.enterContext(patch.object(router, "resolve_key", return_value=""))
        self.memory = Memory(self.root / "test.db")
        self.addCleanup(self.memory.close)
        self.brain = Brain(self.memory)
        self.brain.voice_on = False

    def test_natural_app_uses_local_handler_no_model(self):
        with patch("zeno.brain.call_brain", side_effect=AssertionError), \
             patch.object(workstation, "open_app", return_value={"ok": True, "detail": "launched calc"}) as launch:
            result = run_turn(self.brain, "Could you open Calculator for me?", "voice")
            self.assertEqual(result["status"], "done")
            launch.assert_called_once_with("calculator")
            launch.return_value = {"ok": False, "detail": "Missing app"}
            self.assertEqual(run_turn(self.brain, "please launch calculator", "text")["status"], "failed")

    def test_natural_and_tool_reminders(self):
        with patch("zeno.brain.call_brain", side_effect=AssertionError):
            for text in ("remind me in 2 minutes to check mail", "please remind me to stretch in 2 minutes"):
                self.assertEqual(run_turn(self.brain, text, "text")["status"], "done")
            execute_tool_call(self.brain, "add_reminder", {"text": "Walk", "minutes": 2})
        items = workstation.list_reminders()
        self.assertEqual(len(items), 3)
        for item in items:
            self.assertAlmostEqual(item["due_at"]-item["created_at"], 120, places=1)

    def test_opencode_proposal_stops_for_approval_and_retains_receipt(self):
        proposal = json.dumps({"tool": "desktop_control", "arguments": {"do": "key", "key": "enter"}})
        with patch.object(opencode_service, "discover_service_url", return_value="http://localhost"), \
             patch.object(opencode_service, "service_auth", return_value=None), \
             patch.object(opencode_service, "_generate_call", return_value=proposal) as generate, \
             patch("zeno.hands.perform") as perform:
            turn = run_turn(self.brain, "Would you please press enter for me?", "voice")
            self.assertEqual(turn["status"], "waiting_approval")
            self.assertTrue(turn["approval_id"])
            self.assertIn("desktop_control", generate.call_args.args[2])
            self.assertEqual(generate.call_count, 1)
            self.assertEqual(self.memory.recent_turns()[0]["approval_id"], turn["approval_id"])
            self.assertEqual(self.brain._decide_action(turn["approval_id"], False).status, "denied")
            perform.assert_not_called()

    def test_local_proposals_are_scoped_and_typed(self):
        tools = ToolMenu(CHAT_TOOLS, "Which windows are open?")
        with patch.object(opencode_local, "ensure_server", return_value="local"), \
             patch.object(opencode_local, "_prompt_once", return_value='{"tool":"list_windows","arguments":{}}') as ask:
            response = opencode_local.call_local("private earlier history", None, ["test"], "", tools)
        self.assertEqual(response["tool_calls"][0]["name"], "list_windows")
        self.assertNotIn("earlier history", ask.call_args.args[2])
        _, allowed = proposal_prompt("", tools)
        for text in ('{"tool":"open_app","arguments":{"name":"calc"}}',
                     '{"tool":"list_windows","arguments":{"limit":true}}',
                     '{"tool":"list_windows","arguments":{"extra":"x"}}', '{}'):
            self.assertTrue(proposal_result({"content":text}, allowed)["clarification"])

    def test_live_model_is_cleared_even_on_failure(self):
        def unavailable():
            report_model("second-choice")
            self.assertEqual(router.route_status()["active"][-1]["model"], "second-choice")
            raise ProviderError("unavailable", "fixture only")
        with self.assertRaises(ProviderError):
            router._try("opencode-local", unavailable, "first-choice")
        status = router.route_status()
        self.assertEqual(status["active"], [])
        self.assertEqual(status["last_route"]["outcome"], "unavailable")
        self.assertNotIn("fixture only", str(status))

    def test_pinned_facts_across_restart(self):
        fact = self.memory.remember("My favorite fruit is mango")
        self.memory.remember("My favorite fruit is pear")
        self.memory.pin_fact(fact, True)
        other = Memory(self.memory.db_path)
        self.addCleanup(other.close)
        self.assertEqual(other.recall("fruit")[0]["id"], fact)
        self.assertEqual(other.recall("pear")[0]["pinned"], 0)
        other.pin_fact(fact, False)
        self.assertNotEqual(other.recall("fruit")[0]["id"], fact)

