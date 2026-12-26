"""Tests for all 11 hidden-gem features across Phases 1-4."""
from __future__ import annotations

import json
import tempfile
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

from zeno import config
from zeno.brain import Brain
from zeno.council import run_council
from zeno.dashboard import serve_async
from zeno.ingest_router import auto_ingest, classify_content
from zeno.insights import analyze_patterns
from zeno.memory import Memory
from zeno.printable import export_printable_html
from zeno.simulator import Simulator


class HiddenGemsUnitTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        cfg_patch = mock.patch.object(config, "CONFIG_DIR", Path(self.tmp.name) / "config")
        cfg_patch.start()
        self.addCleanup(cfg_patch.stop)
        self.mem = Memory(Path(self.tmp.name) / "zeno.db")
        self.addCleanup(self.mem.close)
        self.brain = Brain(self.mem)

    def test_council_review_returns_grounded_reply(self):
        self.brain.second_brain.save("business", "Margin Floor", "Keep >= 50% gross margin.")
        res = run_council(
            "Should I discount my store prices?",
            second_brain=self.brain.second_brain,
            preferred_domains=("business",),
            answer_fn=lambda prompt, **kw: {"content": "1. Operator: OK\n2. Growth: OK\n3. Risk: Margin floor [S1]\n4. Recommendation: Test bundle instead."},
        )
        self.assertTrue(res["ok"])
        self.assertGreaterEqual(res["sources"], 1)
        self.assertIn("Recommendation", res["reply"])

    def test_simulator_exam_loop_and_weak_card_capture(self):
        sim = Simulator()
        q = sim.start("exam", "Physics", answer_fn=lambda p, **kw: {"content": "State Newton's second law."})
        self.assertTrue(sim.active)
        self.assertIn("Newton", q)
        fb = sim.answer("Force equals speed.", suite=self.brain.suite, answer_fn=lambda p, **kw: {"content": "Score 2/10 — incorrect, F=ma. Next: explain inertia."})
        self.assertIn("2/10", fb)
        self.assertEqual(self.brain.suite.card_stats()["total"], 1)
        self.assertIn("Ended exam simulator", sim.stop())
        self.assertFalse(sim.active)

    def test_time_machine_patterns_and_decision_review_loop(self):
        self.brain.suite.deal_add("Stale Lead", "Acme", 1000, "2026-01-01", "Call back")
        self.brain.suite.card_add("Chem", "What is H2O?", "Water")
        did = self.brain.suite.decision_add("Raise Price", "Improve margin", "+15% revenue", "2026-01-01")
        self.assertEqual(len(self.brain.suite.decision_due(today="2026-12-20")), 1)
        pat = analyze_patterns(self.brain.suite, today="2026-12-20")
        self.assertGreaterEqual(pat["count"], 2)
        updated = self.brain.suite.decision_review(did, "Conversions held steady, profit up 12%.", second_brain=self.brain.second_brain)
        self.assertEqual(updated["status"], "reviewed")
        self.assertTrue(self.brain.second_brain.recall("Raise Price", domain="business"))

    def test_auto_ingest_classifies_and_imports_real_formats(self):
        self.assertEqual(classify_content("Alice,P\nBob,A"), "attendance_csv")
        self.assertEqual(classify_content("https://example.com/item"), "product_url")
        att = auto_ingest("Alice,P\nBob,A\nCara,L", second_brain=self.brain.second_brain, suite=self.brain.suite)
        self.assertTrue(att["ok"])
        self.assertEqual(att["kind"], "attendance_csv")
        notes = auto_ingest("Q: Unit of force?\nA: Newton.", subject="Physics", second_brain=self.brain.second_brain, suite=self.brain.suite)
        self.assertTrue(notes["ok"])
        self.assertEqual(notes["cards_added"], 1)
        url = auto_ingest("https://example.com/product", second_brain=self.brain.second_brain, suite=self.brain.suite)
        self.assertEqual(url["kind"], "product_url")

    def test_printable_html_escapes_user_content(self):
        res = export_printable_html(
            "School Notice <script>alert(1)</script>",
            "Meeting at 10 AM.\nBring ID.",
            out_dir=Path(self.tmp.name),
        )
        self.assertTrue(res["ok"])
        html = Path(res["path"]).read_text(encoding="utf-8")
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertIn("&lt;script&gt;", html)

    def test_strict_docs_screen_coach_desk_preset_and_one_sentence_automation(self):
        config.set_interaction({"strict_docs": True})
        self.brain.handle("school mode")
        with mock.patch("zeno.brain.call_brain", return_value={"content": "No source [S1]."}) as cb:
            self.brain.chat("When is the exam holiday?")
        self.assertIn("STRICT DOCUMENT LOCK", cb.call_args.args[0])

        # Mode briefing
        self.assertIn("School briefing", self.brain.handle("brief me"))

        # One-sentence automation is approval-gated and adds a real job when approved
        queued = self.brain.handle("every morning at 8am briefing")
        self.assertIn("Approval", queued)
        aid = self.brain.memory.pending_approvals()[0]["id"]
        self.brain.memory.decide(aid, True)
        res = self.brain._execute_approved(aid)
        self.assertEqual(res.status, "done")
        self.assertIn("08:00", str(res))

        # Desk autopilot preset is approval-gated
        self.brain.handle("business mode")
        desk = self.brain.handle("desk setup business")
        self.assertIn("Approval", desk)

    def test_lab_api_endpoints(self):
        server = serve_async(self.brain, port=0)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_port}"
        html = urllib.request.urlopen(base + "/legacy").read().decode("utf-8")
        self.assertIn('id="mpanel-lab"', html)
        self.assertIn('id="setting-strict-docs"', html)
        self.assertIn('id="setting-sound-cues"', html)
        token = html.split('name="zeno-token" content="', 1)[1].split('"', 1)[0]

        brief = json.loads(urllib.request.urlopen(urllib.request.Request(base + "/api/brief", headers={"X-Zeno-Token": token})).read().decode("utf-8"))
        self.assertIn("briefing", brief["text"].lower())
        ins = json.loads(urllib.request.urlopen(urllib.request.Request(base + "/api/patterns", headers={"X-Zeno-Token": token})).read().decode("utf-8"))
        self.assertTrue(ins["ok"])


if __name__ == "__main__":
    unittest.main()
