"""Tests for upgraded agents ON/OFF gating, escalation, and per-profile brand profile."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from zeno import agents, brand_profile, business_squad, call_draft, content_queue, entrepreneur_tools, invoice_draft, receptionist, site_inspector, template_filler
from zeno.brain import Brain
from zeno.memory import Memory


class TestAgentsUpgrade(unittest.TestCase):
    def test_school_agent_and_new_command_mappings(self):
        self.assertIn("school", agents.AGENT_BY_ID)
        expected = {
            "parent notes list": "school",
            "syllabus math": "school",
            "substitute period 3": "school",
            "attendance summary": "school",
            "invoice Acme | $100 | work": "sales",
            "send email a@b.com | hi | yo": "sales",
            "call +1 555 234 5678 | book": "operator",
            "inspect site linear.app": "researcher",
            "launch squad tutoring app": "marketer",
            "night prep": "operator",
            "self upgrade add timer": "builder",
            "agy task fix test": "builder",
            "coding status": "architect",
            "premarket": "trader",
        }
        for cmd, owner in expected.items():
            self.assertEqual(agents.agent_for_command(cmd), owner, f"Wrong owner for: {cmd}")

    def test_toggle_persistence_and_guardian_protection(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            self.assertTrue(agents.is_agent_enabled("sales", data_dir=d))
            agents.set_agent_enabled("sales", False, data_dir=d)
            self.assertFalse(agents.is_agent_enabled("sales", data_dir=d))
            self.assertTrue(agents.is_agent_enabled("operator", data_dir=d))
            with self.assertRaises(ValueError):
                agents.set_agent_enabled("guardian", False, data_dir=d)
            agents.set_agent_enabled("sales", True, data_dir=d)
            self.assertTrue(agents.is_agent_enabled("sales", data_dir=d))

    def test_paused_agent_blocks_brain_command(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            agents.set_agent_enabled("sales", False, data_dir=d)
            with patch.object(agents, "_state_path", return_value=d / "agents_state.json"):
                mem = Memory(d / "mem.sqlite")
                try:
                    brain = Brain(memory=mem)
                    out = brain.handle("invoice Acme | $500 | Design")
                    self.assertIn("paused", str(out).lower())
                    self.assertIn("Sales", str(out))
                finally:
                    if hasattr(mem, "close"):
                        mem.close()
                    elif hasattr(mem, "_conn"):
                        mem._conn.close()

    def test_escalation_guardrail_flags_high_stakes_only(self):
        esc, reason = agents.check_escalation("email john@x.com telling him legal advice to sue")
        self.assertTrue(esc)
        self.assertIn("Escalated", reason)
        esc2, _ = agents.check_escalation("burst pipe in basement right now")
        self.assertTrue(esc2)
        esc3, _ = agents.check_escalation("send email promising a discount guarantee")
        self.assertTrue(esc3)
        self.assertFalse(agents.check_escalation("What is a derivative in calculus?")[0])


class TestBrandProfile(unittest.TestCase):
    def test_per_profile_isolation_and_reset(self):
        with tempfile.TemporaryDirectory() as t1, tempfile.TemporaryDirectory() as t2:
            d1, d2 = Path(t1), Path(t2)
            saved = brand_profile.save_brand_profile(
                {"org_name": "Acme LLC", "currency": "INR", "tone": "formal", "reply_length": "detailed"},
                data_dir=d1,
            )
            self.assertEqual(saved["org_name"], "Acme LLC")
            self.assertEqual(saved["currency"], "INR")
            self.assertTrue(saved["history"])
            # Second vault stays completely isolated
            other = brand_profile.load_brand_profile(data_dir=d2)
            self.assertEqual(other["org_name"], "")
            self.assertEqual(other["currency"], "USD")
            # Reset clears vault cleanly
            fresh = brand_profile.reset_brand_profile(data_dir=d1)
            self.assertEqual(fresh["org_name"], "")
            self.assertEqual(fresh["currency"], "USD")

    def test_auto_injection_into_invoice_call_squad_and_persona(self):
        bp = {
            **brand_profile.default_profile(),
            "org_name": "BrightPath Studio",
            "audience": "school principals",
            "offer": "automation dashboards",
            "currency": "INR",
            "tone": "warm",
            "reply_length": "balanced",
        }
        block = brand_profile.persona_block(bp)
        self.assertIn("BrightPath Studio", block)
        self.assertIn("school principals", block)
        self.assertIn("warm", block)

        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(brand_profile, "load_brand_profile", return_value=bp):
                inv = invoice_draft.draft_invoice("Greenwood School", "15000", "Setup", out_dir=Path(tmp))
                self.assertEqual(inv["currency"], "INR")
                html_out = Path(inv["path"]).read_text(encoding="utf-8")
                self.assertIn("BrightPath Studio", html_out)

                cd = call_draft.draft_call("+91 98765 43210", "Confirm demo")
                self.assertIn("BrightPath Studio", cd["script"])

                seen = {}
                def _cap(prompt, system=""):
                    seen["prompt"] = prompt
                    return "ok"
                business_squad.run_business_squad("Attendance tool", answer_fn=_cap)
                self.assertIn("BrightPath Studio", seen["prompt"])
                self.assertIn("school principals", seen["prompt"])

    def test_explicit_style_cue_detection(self):
        self.assertEqual(brand_profile.detect_style_preference("keep replies shorter please"), ("reply_length", "concise"))
        self.assertEqual(brand_profile.detect_style_preference("be more formal"), ("tone", "formal"))
        self.assertEqual(brand_profile.detect_style_preference("use INR"), ("currency", "INR"))
        self.assertIsNone(brand_profile.detect_style_preference("explain how solar panels work"))


class TestPhase2Upgrades(unittest.TestCase):
    def test_seo_and_jsonld_audit(self):
        html_doc = (
            '<html><head><title>Cafe</title>'
            '<meta name="description" content="Best local specialty coffee shop in town.">'
            '<meta property="og:title" content="Cafe">'
            '<link rel="canonical" href="https://cafe.example/">'
            '<script type="application/ld+json">{"@type":"LocalBusiness"}</script>'
            '</head><body><h1>Welcome</h1></body></html>'
        )
        res = site_inspector.analyze_html("https://cafe.example", html_doc)
        self.assertTrue(res["seo"]["meta_description"])
        self.assertEqual(res["seo"]["h1_count"], 1)
        self.assertIn("LocalBusiness", res["seo"]["jsonld_types"])
        self.assertEqual(res["seo"]["gaps"], [])

    def test_receptionist_six_rule_triage(self):
        self.assertEqual(receptionist.triage_message("burst pipe in lobby!")["rule"], "emergency")
        self.assertEqual(receptionist.triage_message("Guaranteed ranking SEO package")["rule"], "spam")
        hit = receptionist.triage_message(
            "checking order",
            caller="Acme",
            deals=[{"client": "Acme Corp", "stage": "proposal"}],
        )
        self.assertEqual(hit["rule"], "existing_client")
        self.assertEqual(receptionist.triage_message("hello", is_after_hours=True)["rule"], "after_hours")
        self.assertEqual(receptionist.triage_message("Can I get pricing for a demo?")["rule"], "sales")
        self.assertEqual(receptionist.triage_message("What are your office hours?")["rule"], "general")

    def test_days_of_cover_and_po_draft(self):
        cov = entrepreneur_tools.days_of_cover(20, 4, lead_time_days=7)
        self.assertEqual(cov["days_cover"], 5.0)
        self.assertTrue(cov["reorder_now"])
        with tempfile.TemporaryDirectory() as tmp:
            po = entrepreneur_tools.draft_purchase_order("SupplierX", "SKU-1", 10, 25.5, out_dir=Path(tmp))
            self.assertTrue(po["ok"])
            self.assertEqual(po["total"], 255.0)
            self.assertTrue(Path(po["path"]).is_file())


class TestPhase3Upgrades(unittest.TestCase):
    def test_template_filler_reports_missing_and_disclaimer(self):
        with tempfile.TemporaryDirectory() as tmp:
            res = template_filler.fill_template(
                "nda",
                {"counterparty": "Acme Labs"},
                out_dir=Path(tmp),
            )
            self.assertTrue(res["ok"])
            self.assertIn("not legal", res["content"].lower())
            self.assertIn("Acme Labs", res["content"])
            self.assertIn("purpose", res["missing"])
            self.assertTrue(Path(res["path"]).is_file())

    def test_content_queue_is_honest_and_isolated(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            q = content_queue.enqueue_post("instagram", "Launch post draft", data_dir=d)
            self.assertTrue(q["ok"])
            self.assertEqual(q["item"]["status"], "pending_approval")
            summary = content_queue.queue_summary(data_dir=d)
            self.assertEqual(summary["count"], 1)
            self.assertIn("Launch post draft", summary["text"])


if __name__ == "__main__":
    unittest.main()
