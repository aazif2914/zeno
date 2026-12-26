"""Tests for lightweight fillers, secret-path guard, and 1-Euro hand smoothing."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from zeno import business_squad, call_draft, devtools, email_send, fillers, hand_tracking, invoice_draft, mcp_files_server, natural_intents, night_prep, security_shield, self_upgrade, site_inspector, voice


class TestFillers(unittest.TestCase):
    def test_split_tool_name_mcp_and_pretty(self):
        self.assertEqual(fillers.split_tool_name("mcp__playwright__browser_click"), ("playwright", "browser_click"))
        self.assertEqual(fillers.split_tool_name("gmail · read_inbox"), ("gmail", "read_inbox"))
        self.assertEqual(fillers.split_tool_name("premarket"), ("", "premarket"))

    def test_for_tool_specificity_and_fallback(self):
        self.assertIn(fillers.for_tool("mcp__playwright__browser_click"), ("Opening the browser.", "Navigating now."))
        self.assertIn(fillers.for_tool("premarket"), ("Pulling the figures.", "Checking the market data."))
        self.assertIn(fillers.for_tool("syllabus"), ("Checking school records.", "Pulling that schedule."))
        self.assertIn(fillers.for_tool("completely_unknown_tool"), fillers.WORKING)

    def test_no_immediate_repeat(self):
        first = fillers.working()
        for _ in range(10):
            nxt = fillers.working()
            self.assertNotEqual(nxt, first)
            first = nxt


class TestSecretPathGuard(unittest.TestCase):
    def test_blocks_sensitive_dirs_and_files(self):
        for p in (
            "/home/user/.ssh/id_rsa",
            "C:\\Users\\a\\.aws\\credentials",
            "project/.env",
            "project/.env.local",
            "keys.json",
            "certs/server.pem",
            "wallet/vault.kdbx",
            "/home/u/.config/gh/hosts.yml",
        ):
            self.assertTrue(security_shield.is_secret_path(p), f"Expected blocked: {p}")

    def test_allows_normal_project_files(self):
        for p in ("zeno/brain.py", "README.md", "data/notes.sqlite", "environment.txt"):
            self.assertFalse(security_shield.is_secret_path(p), f"Expected allowed: {p}")

    def test_mcp_files_server_rejects_secret(self):
        with self.assertRaises(ValueError):
            mcp_files_server._safe(".env")
        with self.assertRaises(ValueError):
            mcp_files_server._safe("keys.json")
        self.assertIsInstance(mcp_files_server._safe("zeno/__init__.py"), Path)


class TestOneEuroFilter(unittest.TestCase):
    def test_smooths_jitter_and_tracks_step(self):
        f = hand_tracking.OneEuro(min_cutoff=1.0, beta=0.4)
        self.assertAlmostEqual(f.filter(0.5, 0.0), 0.5)
        jittered = [0.5 + (0.02 if i % 2 == 0 else -0.02) for i in range(10)]
        outs = [f.filter(v, (i + 1) * 0.016) for i, v in enumerate(jittered)]
        self.assertLess(max(abs(o - 0.5) for o in outs), 0.02)
        moved = f.filter(0.95, 0.2)
        self.assertGreater(moved, 0.60)
        f.reset()
        self.assertAlmostEqual(f.filter(0.1, 1.0), 0.1)


class TestSiteInspector(unittest.TestCase):
    def test_detects_frameworks_and_motion(self):
        html = """
        <html><head><title>Demo 3D</title>
        <link rel="stylesheet" href="/_next/static/app.css">
        <script src="https://cdnjs.cloudflare.com/ajax/libs/gsap/3.12.5/gsap.min.js"></script>
        <script src="/three.min.js"></script>
        </head><body><canvas id="gl"></canvas></body></html>
        """
        res = site_inspector.analyze_html("https://example.com", html, {"server": "Vercel"})
        self.assertTrue(res["ok"])
        self.assertIn("Next.js", res["stack"]["framework"])
        self.assertIn("Three.js", res["stack"]["motion_3d"])
        self.assertIn("GSAP", res["stack"]["motion_3d"])
        self.assertIn("Vercel", res["stack"]["hosting"])
        self.assertEqual(res["canvases"], 1)

    def test_blocks_local_ssrf(self):
        res = site_inspector.inspect_site("http://127.0.0.1:8080")
        self.assertFalse(res["ok"])
        self.assertIn("Blocked", res["text"])


class TestInvoiceDraft(unittest.TestCase):
    def test_parse_amount_currencies(self):
        self.assertEqual(invoice_draft.parse_amount("$2,500"), (2500.0, "USD"))
        self.assertEqual(invoice_draft.parse_amount("INR 12000"), (12000.0, "INR"))
        with self.assertRaises(ValueError):
            invoice_draft.parse_amount("free")

    def test_writes_escaped_draft_html(self):
        with tempfile.TemporaryDirectory() as tmp:
            res = invoice_draft.draft_invoice(
                "Acme <Corp>",
                "$2,500",
                "AI reputation build",
                out_dir=Path(tmp),
            )
            self.assertTrue(res["ok"])
            content = Path(res["path"]).read_text(encoding="utf-8")
            self.assertIn("Acme &lt;Corp&gt;", content)
            self.assertIn("$2,500.00", content)
            self.assertIn("Draft", content)


class TestBusinessSquad(unittest.TestCase):
    def test_generates_and_saves_with_custom_answer_fn(self):
        with tempfile.TemporaryDirectory() as tmp:
            res = business_squad.run_business_squad(
                "AI study planner",
                out_dir=Path(tmp),
                answer_fn=lambda prompt, system="": "1. Market Researcher\n- Schools.\n5. Day-1 Action\n- Call 3 principals.",
            )
            self.assertTrue(res["ok"])
            self.assertFalse(res["offline_template"])
            self.assertTrue(Path(res["path"]).is_file())
            self.assertIn("AI study planner", Path(res["path"]).read_text(encoding="utf-8"))

    def test_offline_fallback_when_model_fails(self):
        def boom(*_args, **_kwargs):
            raise RuntimeError("offline")

        res = business_squad.run_business_squad("Local bakery SaaS", answer_fn=boom)
        self.assertTrue(res["ok"])
        self.assertTrue(res["offline_template"])
        self.assertIn("Market Researcher", res["text"])


class TestNightPrep(unittest.TestCase):
    def test_builds_and_saves_morning_pack(self):
        class _FakeMem:
            def pending_actions(self):
                return [{"id": 7, "summary": "Send invoice draft to Acme"}]

        class _FakeSuite:
            def deal_due(self, _today):
                return [{"client": "Acme", "stage": "proposal"}]

        with tempfile.TemporaryDirectory() as tmp:
            res = night_prep.build_night_prep(
                out_dir=Path(tmp),
                memory=_FakeMem(),
                suite=_FakeSuite(),
                briefing_fn=lambda: "2 open goals today.",
                news_fn=lambda: {"ok": True, "items": [{"title": "Markets steady"}]},
            )
            self.assertTrue(res["ok"])
            self.assertEqual(res["pending_count"], 1)
            self.assertEqual(res["due_count"], 1)
            self.assertEqual(res["news_count"], 1)
            saved = Path(res["path"]).read_text(encoding="utf-8")
            self.assertIn("Send invoice draft to Acme", saved)
            self.assertIn("Acme (proposal)", saved)
            self.assertIn("Markets steady", saved)


class TestCallDraftAndTtsLatch(unittest.TestCase):
    def test_drafts_dry_run_call_script(self):
        with tempfile.TemporaryDirectory() as tmp:
            res = call_draft.draft_call("+1 555-234-5678", "Book table for 3 at 8 PM", out_dir=Path(tmp))
            self.assertTrue(res["ok"])
            self.assertEqual(res["status"], "pending_approval")
            self.assertIn("Book table for 3 at 8 PM", res["script"])
            self.assertTrue(Path(res["path"]).is_file())
        with self.assertRaises(ValueError):
            call_draft.draft_call("123", "Too short")

    def test_tts_latches_after_three_failures(self):
        voice.reset_tts_latches()
        voice._record_tts_result("demo-engine", False)
        voice._record_tts_result("demo-engine", False)
        self.assertNotIn("demo-engine", voice._tts_latched)
        voice._record_tts_result("demo-engine", False)
        self.assertIn("demo-engine", voice._tts_latched)
        voice.reset_tts_latches()
        self.assertNotIn("demo-engine", voice._tts_latched)


class TestDualCodingEngines(unittest.TestCase):
    def test_coding_engines_status_shape(self):
        res = devtools.coding_engines_status()
        self.assertIn("opencode", res)
        self.assertIn("antigravity", res)
        self.assertIn("Coding agent engines:", res["text"])

    def test_antigravity_missing_cli_is_honest(self):
        from unittest.mock import patch

        with patch.object(devtools, "find_antigravity_cli", return_value=""):
            res = devtools.run_dev_task("add tests", engine="antigravity")
            self.assertFalse(res["ok"])
            self.assertEqual(res["engine"], "antigravity")
            self.assertIn("agy", res["detail"])


class TestNaturalIntents(unittest.TestCase):
    def test_rewrites_everyday_sentences(self):
        self.assertEqual(
            natural_intents.rewrite_natural_intent("draft an invoice for Mike Johnson for $2,500 for AI build"),
            "invoice Mike Johnson | $2,500 | AI build",
        )
        self.assertEqual(
            natural_intents.rewrite_natural_intent("reverse engineer igloo.inc"),
            "inspect site igloo.inc",
        )
        self.assertEqual(
            natural_intents.rewrite_natural_intent("prep my morning"),
            "night prep",
        )
        self.assertEqual(
            natural_intents.rewrite_natural_intent("call +1 555-234-5678 to book a table for 3 at 8 pm"),
            "call +1 555-234-5678 | book a table for 3 at 8 pm",
        )
        self.assertEqual(
            natural_intents.rewrite_natural_intent("add a habit tracker to your interface"),
            "self upgrade add habit tracker",
        )
        self.assertEqual(
            natural_intents.rewrite_natural_intent("use antigravity to fix login bug"),
            "agy task fix login bug",
        )
        self.assertEqual(
            natural_intents.rewrite_natural_intent("build a launch plan for school AI tutor"),
            "launch squad school AI tutor",
        )
        self.assertEqual(
            natural_intents.rewrite_natural_intent("email john@acme.com about Invoice 12 saying Please review attached"),
            "send email john@acme.com | Invoice 12 | Please review attached",
        )

    def test_leaves_normal_chat_alone(self):
        for s in ("How are you today?", "Tell me about photosynthesis", "What is a call option?"):
            self.assertEqual(natural_intents.rewrite_natural_intent(s), s)


class TestVerifiedSelfUpgrade(unittest.TestCase):
    def test_detects_changed_file_and_verifies_compile_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "zeno").mkdir()
            target = root / "zeno" / "demo.py"
            target.write_text("x = 1\n", encoding="utf-8")

            def bad_agent(_prompt, _cwd, engine="auto"):
                target.write_text("def broken(:\n", encoding="utf-8")
                return {"ok": True, "engine": "opencode", "output": "edited"}

            res = self_upgrade.run_verified_self_upgrade("break it", root, runner_fn=bad_agent)
            self.assertFalse(res["ok"])
            self.assertFalse(res["compile_ok"])
            self.assertIn("FAILED CHECKS", res["text"])
            self.assertIn("zeno\\demo.py" if "\\" in str(res["changed"][0]) else "zeno/demo.py", res["changed"])

    def test_honest_twilio_error_without_credentials(self):
        from unittest.mock import patch

        with patch.dict("os.environ", {}, clear=True):
            res = call_draft.execute_twilio_call("+1 555-234-5678", "Hello")
            self.assertFalse(res["ok"])
            self.assertEqual(res["mode"], "dry_run")
            self.assertIn("Twilio credentials", res["detail"])

    def test_honest_smtp_error_without_credentials(self):
        from unittest.mock import patch

        with patch.dict("os.environ", {}, clear=True):
            res = email_send.send_email_smtp("john@acme.com", "Invoice", "Hello")
            self.assertFalse(res["ok"])
            self.assertEqual(res["mode"], "dry_run")
            self.assertIn("SMTP credentials", res["detail"])
        with self.assertRaises(ValueError):
            email_send.validate_email("not-an-email")


if __name__ == "__main__":
    unittest.main()
