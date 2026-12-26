"""Tests for ZenO Autonomous Commerce & Multi-Platform Growth Engine."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from zeno import activity_receipt, agents, commerce_math, commerce_playbooks, flows, growth_engine, mcp_memory_server, natural_intents, proactive_alerts


class TestCommerceMath(unittest.TestCase):
    def test_unit_economics_verdicts(self):
        good = commerce_math.unit_economics(100, 20, shipping=5, fee_pct=3, return_pct=2, currency="USD")
        self.assertEqual(good["verdict"], "SCALE_READY")
        self.assertAlmostEqual(good["contribution_margin"], 70.0)
        bad = commerce_math.unit_economics(50, 45, shipping=10, fee_pct=3, return_pct=5, currency="USD")
        self.assertEqual(bad["verdict"], "KILL_OR_REPRICE")

    def test_discount_impact_and_ccc(self):
        d = commerce_math.discount_impact(40, 20)
        self.assertTrue(d["viable"])
        self.assertAlmostEqual(d["required_volume_lift_pct"], 100.0)
        wiped = commerce_math.discount_impact(20, 25)
        self.assertFalse(wiped["viable"])
        ccc = commerce_math.cash_conversion_cycle(30, 15, 20)
        self.assertEqual(ccc["ccc_days"], 25.0)

    def test_reorder_abc_mer_and_scorecard(self):
        ro = commerce_math.safe_reorder_qty(10, lead_time_days=14, current_stock=50, safety_days=6)
        self.assertEqual(ro["reorder_qty"], 150.0)
        abc = commerce_math.abc_inventory([
            {"sku": "HERO", "revenue": 8000},
            {"sku": "MID", "revenue": 1500},
            {"sku": "DEAD", "revenue": 500},
        ])
        self.assertTrue(abc["ok"])
        self.assertEqual(abc["buckets"]["A"][0]["sku"], "HERO")
        eff = commerce_math.ad_efficiency(10000, 2500, ltv=600, cac=150)
        self.assertEqual(eff["mer"], 4.0)
        self.assertEqual(eff["ltv_cac"], 4.0)
        sc = commerce_math.founder_scorecard(
            cash_collected=5000, revenue=10000, ad_spend=5000, margin_pct=20, overdue_count=2, low_stock_a_skus=1
        )
        self.assertEqual(len(sc["flags"]), 4)


class TestGrowthAndPlaybooks(unittest.TestCase):
    def test_anti_slop_and_repurpose_queue(self):
        cleaned = growth_engine.strip_slop("In today's fast-paced world, this game-changer will unlock the power of growth.")
        self.assertNotIn("game-changer", cleaned.lower())
        self.assertNotIn("unlock the power", cleaned.lower())
        with tempfile.TemporaryDirectory() as tmp:
            res = growth_engine.repurpose_topic("AI study planner", queue_all=True, data_dir=Path(tmp))
            self.assertTrue(res["ok"])
            self.assertEqual(len(res["assets"]), 6)
            self.assertEqual(len(res["queued_ids"]), 6)

    def test_playbooks_seed_idempotently(self):
        class _FakeSB:
            def __init__(self):
                self.notes = []

            def list_notes(self, limit=500):
                return self.notes

            def add_note(self, domain, title, content, kind="note"):
                self.notes.append({"domain": domain, "title": title, "content": content, "kind": kind})

        sb = _FakeSB()
        first = commerce_playbooks.seed_playbooks(sb)
        self.assertEqual(first["added"], len(commerce_playbooks.PLAYBOOKS))
        second = commerce_playbooks.seed_playbooks(sb)
        self.assertEqual(second["added"], 0)
        self.assertEqual(second["skipped"], len(commerce_playbooks.PLAYBOOKS))

    def test_agent_mappings_and_weekly_flow_template(self):
        self.assertEqual(agents.agent_for_command("unit econ 100 25"), "sales")
        self.assertEqual(agents.agent_for_command("repurpose AI tutor"), "creator")
        self.assertEqual(agents.agent_for_command("seed playbooks"), "memory")
        self.assertTrue(any(t["id"] == "weekly-founder-loop" for t in flows.STARTER_TEMPLATES))


class TestReceiptAndAlerts(unittest.TestCase):
    def test_today_receipt_and_alerts_are_honest(self):
        import datetime

        class _FakeMem:
            def pending_actions(self):
                return [{"id": 1, "summary": "Approve email"}]

        class _FakeSuite:
            def deal_due(self, _today):
                return [{"due_date": "2020-01-01", "client": "Acme"}]

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            inv_dir = root / "invoices"
            inv_dir.mkdir()
            (inv_dir / f"INV-{datetime.date.today().strftime('%Y%m%d')}-acme.html").write_text("draft", encoding="utf-8")

            rec = activity_receipt.build_today_receipt(data_dir=root, memory=_FakeMem())
            self.assertEqual(rec["artifacts"]["invoices"], 1)
            self.assertEqual(rec["pending_approvals"], 1)
            self.assertIn("1 invoices", rec["text"])

            al = proactive_alerts.check_alerts(data_dir=root, memory=_FakeMem(), suite=_FakeSuite(), today="2026-12-24")
            self.assertEqual(al["count"], 2)
            self.assertIn("Approvals", al["text"])
            self.assertIn("overdue", al["text"])

            self.assertEqual(natural_intents.rewrite_natural_intent("what did you do today?"), "today summary")
            self.assertEqual(natural_intents.rewrite_natural_intent("check my alerts"), "alerts check")


class TestMcpMemoryServer(unittest.TestCase):
    def test_save_search_memory_and_brand_profile_over_mcp(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            saved = mcp_memory_server.call_tool(
                "save_note",
                {
                    "domain": "business",
                    "title": "Pricing Gate",
                    "content": "Target at least 3x markup before paid ads. Secret sk-1234567890abcdefghijklmnop",
                },
                data_dir=root,
            )
            self.assertIn("Saved note", saved["content"][0]["text"])

            found = mcp_memory_server.call_tool(
                "search_second_brain",
                {"query": "markup"},
                data_dir=root,
            )
            txt = found["content"][0]["text"]
            self.assertIn("Pricing Gate", txt)
            self.assertNotIn("sk-1234567890", txt)

            bp = mcp_memory_server.call_tool("get_brand_profile", {}, data_dir=root)
            self.assertIn("currency", bp["content"][0]["text"])


if __name__ == "__main__":
    unittest.main()
