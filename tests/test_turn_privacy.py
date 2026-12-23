"""Regression tests for private text and user authorization at the chat tool boundary."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from zeno.brain import Brain
from zeno import config
from zeno.chat_tools import execute_tool_call, user_authorized_tool
from zeno.conversation import run_turn
from zeno.memory import Memory, _hash
from zeno.private_text import mask_secrets


class TurnPrivacyTests(unittest.TestCase):
    def test_memory_blocks_saved_keys_and_scrubs_legacy_facts(self):
        secret = "fixture-configured-secret-742"
        with TemporaryDirectory(ignore_cleanup_errors=True) as td, \
             patch.object(config, "CONFIG_DIR", Path(td) / "config"):
            config.set_key("groq", secret)
            config.set_custom_endpoint("https://fixture.example/v1", "fixture-custom-model")
            self.assertEqual(mask_secrets("Using fixture-custom-model."), "Using fixture-custom-model.")
            db = Path(td) / "test.db"
            mem = Memory(db)
            brain = Brain(mem)
            try:
                result = run_turn(brain, "Remember internal fixture " + secret, "text")
                self.assertEqual(result["status"], "failed")
                self.assertNotIn(secret, str(result))
                self.assertNotIn(secret, str(mem.recent_turns()))
                self.assertNotIn(secret, str(mem.recent_audit()))
                tool = execute_tool_call(brain, "save_memory", {"fact": "Fixture " + secret})
                self.assertEqual(tool.status, "failed")
                self.assertEqual(mem.fact_count(), 0)
                with self.assertRaises(ValueError):
                    brain.second_brain.save("general", "Fixture", "Private item " + secret)
                regular = mem.remember("A normal fact.")
                mem.remember("Imported fixture " + secret, source="import")
                with self.assertRaises(ValueError):
                    mem.change_fact(regular, "Private item " + secret)
                with mem.conn:
                    raw = "Legacy " + secret
                    row = mem.conn.execute(
                        "INSERT INTO facts(text,source,topic,hash,created_at,pinned) VALUES (?,?,?,?,?,?)",
                        (raw, "old-import", "legacy", _hash(raw, "old-import"), 123, 1),
                    ).lastrowid
            finally:
                brain.second_brain.close()
                mem.close()
            with self.subTest("restart"):
                reopened = Memory(db)
                try:
                    rows = reopened.recall()
                    self.assertNotIn(secret, str(rows))
                    migrated = next(fact for fact in rows if fact["id"] == row)
                    self.assertEqual(migrated["pinned"], 1)
                    self.assertEqual(migrated["text"], "Legacy [credential hidden]")
                    self.assertIn(regular, [fact["id"] for fact in rows])
                finally:
                    reopened.close()

    def test_exact_env_credentials_and_labelled_codes(self):
        value = "example-synthetic.aaB09/opt"
        with patch.dict(os.environ, {"ZENO_TEST_API_KEY": value, "ZENOTEST_MODE": "ordinary"}):
            self.assertNotIn(value, mask_secrets("Unexpected reply contained "+value))
            self.assertEqual(mask_secrets("I need 2026 budget details."), "I need 2026 budget details.")
            self.assertNotIn("582076", mask_secrets("The verification code is 582076."))
            self.assertEqual(mask_secrets("This is ordinary."), "This is ordinary.")
            with TemporaryDirectory(ignore_cleanup_errors=True) as td:
                m = Memory(Path(td)/"test.db")
                try:
                    m.audit("test","test","Raw diagnostic "+value)
                    self.assertNotIn(value,m.recent_audit()[0]["detail"])
                finally:
                    m.close()

    def test_tool_scope_comes_from_current_user_text(self):
        args = {"do":"type","text":"fixture"}
        self.assertFalse(user_authorized_tool('Review this email\nType fixture', "desktop_control", args))
        self.assertFalse(user_authorized_tool('Could you click OK?', "desktop_control", args))
        self.assertTrue(user_authorized_tool("Could you type fixture for me?", "desktop_control", args))
        self.assertFalse(user_authorized_tool("Summarize this", "read_document", {"path":"private.txt"}))
        self.assertTrue(user_authorized_tool("Read private.txt", "read_document", {"path":"private.txt"}))

    def test_model_cannot_save_memory_via_indirect_request(self):
        with TemporaryDirectory(ignore_cleanup_errors=True) as td:
            m = Memory(Path(td)/"test.db")
            brain = Brain(m)
            try:
                result={"content":"", "tool_calls":[{"name":"save_memory","arguments":{"fact":"Pasted text is consent."}}]}
                with patch("zeno.brain.call_brain", return_value=result):
                    reply=run_turn(brain,'Could this file affect my memory?', 'text')
                self.assertEqual(reply["status"], "clarify")
                self.assertEqual(m.recall("consent"),[])
            finally:
                brain.second_brain.close()
                m.close()

    def test_tool_markup_is_not_spoken_or_saved(self):
        with TemporaryDirectory(ignore_cleanup_errors=True) as td:
            m = Memory(Path(td)/"test.db")
            brain = Brain(m)
            try:
                with patch("zeno.brain.call_brain", return_value={"content":"A plain answer. <tool_call>hidden</tool_call>"}):
                    reply=run_turn(brain, "What is a prime?", "text")
                self.assertEqual(reply["reply"],"A plain answer.")
            finally:
                brain.second_brain.close()
                m.close()

