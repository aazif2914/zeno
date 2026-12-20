import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from zeno import grounding
from zeno.config import mask
from zeno.ecommerce import make_listing, profit
from zeno.learning import (instagram_handle, instagram_post_id,
                               youtube_channel_ref, youtube_video_id)
from zeno.memory import Memory
from zeno.persona import SYSTEM_PROMPT, frame_for_service, is_persona_leak


class TestMemory(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.m = Memory(Path(self.tmp.name) / "t.db")

    def tearDown(self):
        self.m.close()
        self.tmp.cleanup()

    def test_remember_dedupes_and_keeps_source(self):
        a = self.m.remember("Supplier is Acme GmbH", source="https://x.test/v")
        b = self.m.remember("Supplier is Acme GmbH", source="https://x.test/v")
        self.assertGreater(a, 0)
        self.assertEqual(b, -1)
        rows = self.m.recall("Acme")
        self.assertEqual(rows[0]["source"], "https://x.test/v")

    def test_knowledge_dedupe(self):
        self.assertTrue(self.m.add_knowledge("youtube", "abc", "u", "t", "b"))
        self.assertFalse(self.m.add_knowledge("youtube", "abc", "u", "t", "b"))
        self.assertTrue(self.m.knowledge_seen("youtube", "abc"))

    def test_approvals_small_auto_important_gated(self):
        ran, aid = self.m.request_action("price_check", "check rival")
        self.assertTrue(ran)
        self.assertEqual(aid, 0)
        ran, aid = self.m.request_action("publish_product", "push listing")
        self.assertFalse(ran)
        self.assertGreater(aid, 0)
        self.assertEqual(len(self.m.pending_approvals()), 1)
        self.assertTrue(self.m.decide(aid, approve=True))
        self.assertEqual(len(self.m.pending_approvals()), 0)

    def test_cross_thread_use(self):
        import threading
        self.m.remember("thread probe fact", source="test")
        out = {}
        t = threading.Thread(target=lambda: out.update(n=self.m.fact_count()))
        t.start(); t.join()
        self.assertEqual(out["n"], 1)

    def test_watcher_approval_flow(self):
        wid = self.m.add_watcher("youtube", "https://youtube.com/@x", approved=False)
        self.assertEqual(self.m.list_watchers(due_only=True), [])
        self.assertTrue(self.m.approve_watcher(wid))
        w = self.m.list_watchers()[0]
        self.assertEqual(w["approved"], 1)


class TestGrounding(unittest.TestCase):
    def test_verify_numbers_against_sources(self):
        ok, _ = grounding.verify("Price is 1299 with 12% margin",
                                 "price 1,299 margin 12")
        self.assertTrue(ok)
        ok, problems = grounding.verify("Revenue was 999999", "price 1299")
        self.assertFalse(ok)
        self.assertTrue(problems)

    def test_compose_allows_general_answer_without_sources(self):
        out = grounding.compose_grounded_reply("The capital is Paris with 2 million people.", [])
        self.assertEqual(out, "The capital is Paris with 2 million people.")

    def test_compose_abstains_when_sources_cover_nothing(self):
        sources = [{"text": "The supplier is Acme GmbH.", "source": "boss"}]
        out = grounding.compose_grounded_reply(
            "I don't have a source for that, Boss.", sources)
        self.assertEqual(out, grounding.ABSTAIN)

    def test_compose_warns_only_for_cited_unverified_numbers(self):
        sources = [{"text": "The supplier is Acme GmbH.", "source": "boss"}]
        cited = grounding.compose_grounded_reply(
            "Revenue was 999999 [S1].", sources)
        self.assertIn("aren't in my sources", cited)
        general = grounding.compose_grounded_reply(
            "Paris has about 2 million people.", sources)
        self.assertEqual(general, "Paris has about 2 million people.")

    def test_compose_allows_greeting_without_sources(self):
        out = grounding.compose_grounded_reply("Standing by, Boss. What's our next move?", [])
        self.assertIn("Standing by", out)

    def test_compose_rewrites_persona_leak(self):
        # Reference (OpenUltron _persona): rewrite the model's identity
        # into Zeno's in place and keep the answer, don't abstain.
        out = grounding.compose_grounded_reply("I'm Muse Ember, running in OpenCode.", [])
        self.assertIn("Zeno", out)
        self.assertNotIn("Muse", out)
        self.assertNotIn("OpenCode", out)
        self.assertNotEqual(out, grounding.ABSTAIN)


class TestPersonaAndKeys(unittest.TestCase):
    def test_leak_detection(self):
        self.assertTrue(is_persona_leak("Hi. I'm OpenCode (Muse). How can I help"))
        self.assertFalse(is_persona_leak("At your service, Boss."))

    def test_frame_for_service(self):
        framed = frame_for_service(SYSTEM_PROMPT, "hi")
        self.assertIn("User message and context:\nhi", framed)
        self.assertIn("Respond as Zeno", framed)
        plain = frame_for_service("Summarize this CSV.", "data")
        self.assertNotIn("Boss:", plain)

    def test_mask(self):
        self.assertEqual(mask(""), "— missing")
        self.assertEqual(mask("abcdef1234"), "•••1234")


class TestCommerce(unittest.TestCase):
    def test_profit(self):
        r = profit(40, 99, 12, 5)
        self.assertEqual(r["margin"], 42.0)
        self.assertEqual(r["breakeven_price"], 57.0)
        self.assertGreater(r["margin_pct"], 40)

    def test_listing_is_draft_and_grounded(self):
        d = make_listing("Widget", ["Widget fits M4 bolts"], 19.99)
        self.assertEqual(d["status"], "draft")
        self.assertIn("M4 bolts", d["description"])


class TestLearningParsers(unittest.TestCase):
    def test_youtube(self):
        self.assertEqual(youtube_video_id("https://youtube.com/watch?v=dQw4w9WgXcQ"), "dQw4w9WgXcQ")
        self.assertEqual(youtube_video_id("https://youtu.be/dQw4w9WgXcQ?t=9"), "dQw4w9WgXcQ")
        self.assertEqual(youtube_channel_ref("https://youtube.com/@AcmeCo"), "@AcmeCo")
        self.assertEqual(youtube_channel_ref("https://youtube.com/channel/UCabc123"), "channel/UCabc123")

    def test_instagram(self):
        self.assertEqual(instagram_post_id("https://instagram.com/reel/CxYz123/"), "CxYz123")
        self.assertEqual(instagram_handle("https://instagram.com/acme.co/"), "acme.co")
        self.assertEqual(instagram_handle("@acme"), "acme")


class TestBrainCommands(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        from zeno.brain import Brain
        self.brain = Brain(Memory(Path(self.tmp.name) / "b.db"))

    def tearDown(self):
        self.brain.memory.close()
        self.tmp.cleanup()

    def test_remember_and_recall_command(self):
        out = self.brain.handle("remember: supplier is Acme GmbH")
        self.assertIn("remember that", out)
        out = self.brain.handle("memory about Acme")
        self.assertIn("Acme GmbH", out)

    def test_profit_command(self):
        out = self.brain.handle("profit 40 99 12")
        self.assertIn("margin", out.lower())

    def test_draft_listing_needs_approval(self):
        from unittest.mock import patch
        self.brain.handle("remember: widget fits M4 bolts")
        with patch("zeno.config.autonomy_allows", return_value=False):
            out = self.brain.handle("draft listing Widget | 19.99")
        self.assertIn("Approval", out)
        self.assertEqual(len(self.brain.memory.pending_approvals()), 1)

    def test_watch_queue_is_gated(self):
        out = self.brain.handle("watch youtube https://youtube.com/@acme")
        self.assertIn("Approval", out)
        ws = self.brain.memory.list_watchers()
        self.assertEqual(ws[0]["approved"], 0)


class TestServiceDiscovery(unittest.TestCase):
    def test_find_desktop_cli_glob(self):
        import sys
        from zeno.providers import opencode_service as svc
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        exe = "opencode-cli.exe" if sys.platform == "win32" else "opencode-cli"
        d = Path(tmp.name) / "ai.opencode.desktop" / "cli" / "9.9-x64"
        d.mkdir(parents=True)
        (d / exe).write_text("")
        with mock.patch.dict("os.environ", {"APPDATA": tmp.name}):
            found = svc.find_desktop_cli()
        self.assertTrue(found.endswith(exe), found)

    def test_discover_service_url_shapes(self):
        from zeno.providers import opencode_service as svc
        payloads = [
            '{"urls": ["http://127.0.0.1:28894"]}',
            '{"data": {"url": "http://127.0.0.1:1111"}}',
            '{"url": "http://127.0.0.1:2222"}',
        ]
        for payload in payloads:
            done = subprocess.CompletedProcess([], 0, stdout=payload, stderr="")
            with mock.patch.object(svc, "find_desktop_cli", return_value="x"), \
                 mock.patch.object(svc.subprocess, "run", return_value=done):
                self.assertTrue(svc.discover_service_url().startswith("http"))


class TestRouterFallback(unittest.TestCase):
    def test_auto_routes_chat_and_coding_without_extra_provider_calls(self):
        from zeno.providers import router

        with mock.patch.object(router, "load_settings", return_value={"mode": "auto"}), \
             mock.patch.object(router, "resolve_key", return_value="fixture-key") as key, \
             mock.patch.object(router, "call_direct", return_value={"content": "Hello"}) as direct, \
             mock.patch.object(router, "call_service", return_value={"content": "OpenCode"}) as service:
            self.assertEqual(router.call_brain("Hello")["content"], "Hello")
            service.assert_not_called()
            direct.reset_mock()
            self.assertEqual(router.call_brain("Debug this Python function")["content"], "OpenCode")
            direct.assert_not_called()
            service.reset_mock()
            key.return_value = ""
            self.assertEqual(router.call_brain("Hello again")["content"], "OpenCode")
            service.assert_called_once()

    def test_rate_limit_skips_other_keys_and_waits_before_using_the_key_again(self):
        from zeno.providers import router
        from zeno.providers.base import ProviderError
        from zeno.providers.direct import _check_status

        with self.assertRaises(ProviderError) as caught:
            _check_status(mock.Mock(status_code=429, headers={"Retry-After": "30"}), "gemini")
        self.assertEqual(caught.exception.kind, "rate_limit")
        with mock.patch.object(router, "_cooldown", {}), \
             mock.patch.object(router, "load_settings", return_value={"mode": "auto"}), \
             mock.patch.object(router, "resolve_key", side_effect=lambda name: "fixture-key" if name == "gemini" else ""), \
             mock.patch.object(router, "call_direct", side_effect=[caught.exception, {"content": "Key"}]) as direct, \
             mock.patch.object(router, "call_service", return_value={"content": "OpenCode"}) as service, \
             mock.patch.object(router.time, "monotonic", side_effect=[100, 100, 110, 131]):
            self.assertEqual(router.call_brain("Hello")["content"], "OpenCode")
            self.assertEqual(router.call_brain("Another question")["content"], "OpenCode")
            direct.assert_called_once()
            self.assertEqual(service.call_count, 2)
            self.assertEqual(router.call_brain("After the cooldown")["content"], "Key")

    def test_router_falls_through_to_direct(self):
        from zeno.providers.router import call_brain
        with mock.patch("zeno.providers.router.load_settings", return_value={"mode": "auto"}), \
             mock.patch("zeno.providers.router.interaction_settings", return_value={"prefer_ollama": False}), \
             mock.patch("zeno.providers.router.call_ollama", side_effect=Exception("offline model down")), \
             mock.patch("zeno.providers.router.call_service",
                        side_effect=Exception("service down")), \
             mock.patch("zeno.providers.router.call_local",
                        side_effect=Exception("local down")), \
             mock.patch("zeno.providers.router.call_direct") as direct, \
             mock.patch("zeno.providers.router.resolve_key", return_value=""):
            # no keys filled: direct skipped, clean unavailable error
            with self.assertRaises(Exception):
                call_brain("hi")
            # now with a gemini key present, direct should be tried
            direct.return_value = {"content": "Standing by, Boss.", "model": "g",
                                   "via": "direct-gemini", "tool_calls": []}
            with mock.patch("zeno.providers.router.resolve_key",
                            side_effect=lambda p: "k" if p == "gemini" else ""):
                res = call_brain("hi")
            self.assertEqual(res["via"], "direct-gemini")

    def test_auto_fails_over_to_next_direct_key_on_non_rate_limit_error(self):
        from zeno.providers import router
        from zeno.providers.base import ProviderError

        with mock.patch.object(router, "load_settings", return_value={"mode": "auto"}), \
             mock.patch.object(router, "interaction_settings", return_value={"prefer_ollama": False}), \
             mock.patch.object(router, "resolve_key",
                               side_effect=lambda p: "k" if p in ("gemini", "claude") else ""), \
             mock.patch.object(router, "call_direct",
                               side_effect=[ProviderError("auth", "bad gemini key"),
                                            {"content": "From Claude", "via": "direct-claude"}]) as direct, \
             mock.patch.object(router, "call_service") as service:
            res = router.call_brain("hello")
        self.assertEqual(res["content"], "From Claude")
        self.assertEqual(direct.call_count, 2)
        service.assert_not_called()

    def test_chat_retains_large_context_and_auto_learns_user_facts(self):
        import tempfile
        from pathlib import Path
        from zeno import config as cfg
        from zeno.brain import Brain
        from zeno.conversation import run_turn
        from zeno.memory import Memory

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            mem = Memory(Path(td) / "ctx.db")
            try:
                brain = Brain(mem)
                for idx in range(12):
                    mem.save_turn(f"Turn {idx}: " + ("x" * 600), f"Reply {idx}: " + ("y" * 500), "text")
                with mock.patch("zeno.brain.interaction_settings", return_value={"adaptive_context": False}), \
                     mock.patch("zeno.brain.call_brain", return_value={"content": "Got it!"}) as cb:
                    run_turn(brain, "I'm building a school automation project and I love Python", "text")
                prompt_sent = cb.call_args.args[0]
                self.assertGreater(len(prompt_sent), 10_000)
                recalled = mem.recall("school automation", limit=5)
                self.assertTrue(any("school automation" in f["text"].lower() for f in recalled))
                with mock.patch("zeno.brain.interaction_settings", return_value={"adaptive_context": True, "local_only": False, "prefer_ollama": False}), \
                     mock.patch.object(cfg, "resolve_key", return_value=""), \
                     mock.patch("zeno.brain.call_brain", return_value={"content": "Compact!"}) as cb_free:
                    brain.chat("hello again")
                self.assertLess(len(cb_free.call_args.args[0]), 6_500)
            finally:
                mem.close()

    def test_chat_tool_calling_document_ingestion_and_registry(self):
        import tempfile
        from pathlib import Path
        from zeno.brain import Brain
        from zeno.commands import COMMAND_REGISTRY
        from zeno.memory import Memory

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            doc = Path(td) / "notes.md"
            doc.write_text("Zeno school demo covers automation workflows and live research.", encoding="utf-8")
            mem = Memory(Path(td) / "tools.db")
            try:
                brain = Brain(mem)
                ingested = brain.handle(f"learn file {doc}")
                self.assertIn("Indexed notes.md", ingested)
                self.assertTrue(any(c["name"] == "document_ingest" for c in COMMAND_REGISTRY.list_commands()))
                with mock.patch("zeno.brain.call_brain", side_effect=[
                    {"content": "", "tool_calls": [{"name": "recall_memory", "arguments": {"query": "school demo"}}]},
                    {"content": "Your notes say it covers automation workflows and live research."},
                ]) as cb:
                    reply = brain.chat("check memory for what my school demo covers")
                self.assertIn("automation workflows", reply)
                self.assertEqual(cb.call_count, 2)
            finally:
                mem.close()

    def test_chat_uses_live_web_and_natural_workflow_routing(self):
        import tempfile
        from pathlib import Path
        from zeno.brain import Brain
        from zeno.memory import Memory

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            mem = Memory(Path(td) / "web.db")
            try:
                brain = Brain(mem)
                with mock.patch("zeno.brain.scout", return_value=[{
                    "title": "Live Update", "url": "https://example.org/news", "snippet": "Fresh result 2026."
                }]), mock.patch("zeno.brain.call_brain", return_value={"content": "Fresh result 2026 [S1]."}) as cb:
                    out = brain.chat("check online for the latest update")
                self.assertIn("Fresh result", out)
                self.assertIn("https://example.org/news", cb.call_args.args[0])
                plan = brain.handle("plan a workflow for launching a school store")
                self.assertIn("Objective:", plan)
            finally:
                mem.close()


if __name__ == "__main__":
    unittest.main()
