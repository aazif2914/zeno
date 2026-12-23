"""Tests for smart routing failover, tighter coding classification, tool fallback, and Settings/Second Brain UI."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from zeno import config
from zeno.brain import Brain
from zeno.memory import Memory
from zeno.providers import router
from zeno.providers.base import ProviderError


class SmartRoutingTests(unittest.TestCase):
    def setUp(self):
        router._cooldown.clear()
        router._service_cooldown.clear()
        router._route_history.clear()
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        cfg_patch = mock.patch.object(config, "CONFIG_DIR", Path(self.tmp.name))
        cfg_patch.start()
        self.addCleanup(cfg_patch.stop)

    def test_coding_classification_does_not_trap_content_requests(self):
        self.assertEqual(router.routing_purpose("write a script for my YouTube video"), "chat")
        self.assertEqual(router.routing_purpose("design a marketing campaign for my app"), "chat")
        self.assertEqual(router.routing_purpose("create a lesson plan for my class"), "chat")
        self.assertEqual(router.routing_purpose("debug this python function traceback"), "complex")
        self.assertEqual(router.routing_purpose("write unit tests for the module"), "complex")

    def test_auto_mode_switches_to_opencode_on_rate_limit(self):
        keys = {"gemini": "fake-gemini-key", "groq": "fake-groq-key"}
        called = []

        def fake_direct(name, prompt, system, tools=None, image_b64=None):
            called.append(name)
            if name == "gemini":
                raise ProviderError("rate_limit", "HTTP 429", retry_after_s=30)
            return {"content": "Answered via Groq.", "model": "llama-test"}

        with mock.patch.object(router, "resolve_key", side_effect=lambda n: keys.get(n, "")), \
             mock.patch.object(router, "call_direct", side_effect=fake_direct), \
             mock.patch.object(router, "call_streaming", side_effect=fake_direct), \
             mock.patch.object(router, "call_service", return_value={"content": "Via OpenCode.", "model": "model-test"}):
            res = router.call_brain("Hello, help me plan today", mode="auto")
            st = router.route_status()
        self.assertEqual(res["content"], "Via OpenCode.")
        self.assertEqual(called, ["gemini"])
        self.assertIn("gemini", st["configured_keys"])
        self.assertIn("groq", st["configured_keys"])
        self.assertEqual(st["last_route"]["route"], "opencode-desktop")
        self.assertEqual(st["last_route"]["reason"], "API rate limited")

    def test_complex_task_falls_back_to_api_key_when_opencode_unavailable(self):
        keys = {"gemini": "fake-gemini-key"}
        with mock.patch.object(router, "resolve_key", side_effect=lambda n: keys.get(n, "")), \
             mock.patch.object(router, "call_service", side_effect=ProviderError("unavailable", "down")), \
             mock.patch.object(router, "call_local", side_effect=ProviderError("unavailable", "down")), \
             mock.patch.object(router, "call_direct", return_value={"content": "Fixed via key.", "model": "gemini-test"}):
            res = router.call_brain("debug this python function traceback", mode="auto")
        self.assertEqual(res["content"], "Fixed via key.")


class ToolFallbackAndUiTests(unittest.TestCase):
    def test_chat_retries_without_tools_if_tool_call_rejected(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            mem = Memory(Path(td) / "zeno.db")
            self.addCleanup(mem.close)
            brain = Brain(mem)
            with mock.patch(
                "zeno.brain.call_brain",
                side_effect=[ProviderError("bad_request", "tools unsupported"), {"content": "Answered cleanly."}],
            ) as cb:
                out = brain.chat("open my business notes and summarize them")
            self.assertIn("Answered cleanly.", out)
            self.assertEqual(cb.call_count, 2)
            self.assertIsNotNone(cb.call_args_list[0].kwargs.get("tools"))
            self.assertIsNone(cb.call_args_list[1].kwargs.get("tools"))

    def test_dashboard_contains_aligned_settings_and_plain_second_brain(self):
        from zeno.dashboard import PAGE

        self.assertIn('id="prefs-heading"', PAGE)
        self.assertIn('setting-row-aligned', PAGE)
        self.assertIn('Saved Knowledge (Second Brain)', PAGE)
        self.assertIn('id="sb-category-pills"', PAGE)
        self.assertIn('Add example templates', PAGE)


if __name__ == "__main__":
    unittest.main()
