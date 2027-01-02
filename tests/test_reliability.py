"""Offline regression checks across the owner, dashboard and app watcher entry points."""

import base64
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock

from tests import test_app_watch, test_dropshipping_pack as pack
from zeno import auto_policy, config, skills, tool_builder, order_actions
from zeno.brain import Brain
from zeno.connect.live import LiveConnect
from zeno.conversation import run_turn
from zeno.memory import Memory


class Reliability(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(config, "CONFIG_DIR", self.root))
        self.enterContext(patch.object(skills, "SKILLS_DIR", self.root / "skills"))
        self.enterContext(
            patch.object(skills, "REGISTRY_FILE", self.root / "skills/registry.json")
        )
        self.enterContext(
            patch("zeno.coding_bridge.executable", return_value="mock.exe")
        )
        self.enterContext(
            patch(
                "zeno.brain.call_brain",
                side_effect=AssertionError("Unexpected provider"),
            )
        )
        self.mem = self.open()
        self.b = Brain(self.mem)

    def open(self, slug="default"):
        m = Memory(self.root / "test.db", workspace_slug=slug)
        self.addCleanup(m.close)
        return m

    def ask(self, text):
        return run_turn(self.b, text, "voice")

    def approve(self, a):
        return self.b.handle(f"approve {a}")

    def test_discounts_and_spoken_punctuation(self):
        a = self.ask("Create a tool called promo to add 20% discount.")
        self.assertEqual(self.approve(a["approval_id"]).status, "done")
        self.assertEqual(self.ask("Use promo tool on 100.")["reply"], "80")
        self.assertEqual(
            tool_builder.builtin("apply 12.5 percent discount")["expected"], "87.5"
        )
        self.assertEqual(tool_builder.builtin("add 20% tax")["expected"], "120")
        with self.assertRaises(ValueError):
            tool_builder.builtin("add 150% discount")

    def test_misleading_agent_sample_rejected(self):
        with patch(
            "zeno.coding_bridge.generate",
            return_value={"spec": {"formula": "x*3"}, "input": "4", "expected": "12"},
        ):
            aid = self.ask(
                "Build a tool called double to multiply by two with OpenCode"
            )["approval_id"]
            self.assertEqual(self.approve(aid).status, "failed")
            self.assertEqual(self.mem.pending_approvals(), [])

    def test_refusal_and_no_automatic_send(self):
        from zeno.actions import ActionResult

        with patch.object(
            self.b,
            "handle",
            return_value=ActionResult("I don't have the tools.", "failed"),
        ), patch("zeno.coding_bridge.generate") as cli:
            self.assertEqual(
                self.ask("Normalize some titles")["status"], "waiting_approval"
            )
            cli.assert_not_called()

    def test_switch_to_local_after_approval_requested(self):
        with patch("zeno.devtools.run_dev_task") as delegate:
            self.b.handle("dev task add tests")
            aid = self.mem.pending_approvals()[0]["id"]
            config.select_zeno_mode("local")
            self.assertEqual(self.approve(aid).status, "blocked")
            for text in (
                "dev task add tests",
                "agy task add tests",
                "self upgrade change title",
            ):
                self.assertEqual(self.b.handle(text).status, "blocked")
            delegate.assert_not_called()

    def test_drafts_private_and_approval_content(self):
        with patch(
            "zeno.coding_bridge.generate",
            return_value={"source": "def run(query): return query"},
        ):
            aid = self.ask(
                "Build a Python tool called echo to echo text with OpenCode"
            )["approval_id"]
            self.assertEqual(self.approve(aid).status, "done")
        self.assertFalse(skills.list_skills(self.open("other")))
        a = self.b.handle("skill run tool_echo | synthetic order")
        row = self.mem.get_approval(a.approval_id)
        self.assertIn("synthetic order", row["detail"])
        self.assertFalse(self.mem.update_approval_payload(a.approval_id, "{}"))
        with patch("zeno.workstation.due_reminders", return_value=[]):
            (item,) = LiveConnect(self.b, Mock())._inbox()["requests"]
            self.assertFalse(item["ticket"])
        with patch.object(skills, "_run_reviewed_skill") as runner:
            Path(skills.draft_for_review("tool_echo", self.mem)["path"]).write_text(
                "def run(query): return 'changed'"
            )
            self.assertEqual(self.approve(a.approval_id).status, "failed")
            runner.assert_not_called()

    def test_interruption_does_not_replay_or_interrupt_active_owner(self):
        aid = self.ask("Build a tool called cleaner to trim text with OpenCode")[
            "approval_id"
        ]
        self.assertTrue(self.mem.decide(aid, True))
        self.assertTrue(self.mem.claim_approval(aid))
        self.assertEqual(self.open().get_approval(aid)["status"], "executing")
        self.mem.close()
        reopened = self.open()
        self.assertEqual(reopened.get_approval(aid)["status"], "failed")
        self.assertIn("Interrupted", reopened.approval_result(aid)["output"])
        self.assertFalse(reopened.claim_approval(aid))

    def test_abrupt_process_exit(self):
        import subprocess
        import sys

        path = self.root / "interrupted.db"
        script = """from pathlib import Path
import sys, os
from zeno.memory import Memory
m = Memory(Path(sys.argv[1]))
_, aid = m.request_action("tool_draft", "synthetic draft", "{}")
assert m.decide(aid, True)
assert m.claim_approval(aid)
os._exit(23)
"""
        child = subprocess.run([sys.executable, "-B", "-c", script, str(path)],
                               capture_output=True, timeout=25)
        self.assertEqual(child.returncode, 23, child.stderr)
        db = Memory(path)
        self.addCleanup(db.close)
        self.assertEqual(db.get_approval(1)["status"], "failed")
        self.assertIn("Interrupted", db.approval_result(1)["output"])
        self.assertFalse(db.claim_approval(1))

    def test_duplicate_key_requires_matching_reference(self):
        action = "hold_out_of_stock_order"
        auto_policy.update_policy(
            self.mem, enabled=True, actions=[action], max_per_day=1
        )

        def apply(ref):
            return auto_policy.evaluate(
                self.mem, action, order_value="10", reference=ref, idempotency_key="one"
            )

        self.assertTrue(apply("order A")["allowed"])
        self.assertFalse(apply("order A")["allowed"])
        self.assertEqual(apply("order B")["reason"], "duplicate_payload_mismatch")
        self.assertEqual(auto_policy.get_policy(self.mem)["today_used"], 1)

    def test_ui_upgrade_detects_invalid_js_and_deletions(self):
        from zeno.self_upgrade import run_verified_self_upgrade

        js = self.root / "zeno/ui/dashboard.js"
        js.parent.mkdir(parents=True)

        def change(*a, **kw):
            js.write_text("function {")
            return {"ok": True}

        result = run_verified_self_upgrade("test", self.root, runner_fn=change)
        self.assertFalse(result["verified"])
        self.assertIn("dashboard.js", str(result["changed"]))

        def remove(*a, **kw):
            js.unlink()
            return {"ok": True}

        self.assertIn(
            "Deleted",
            run_verified_self_upgrade("test", self.root, runner_fn=remove)["detail"],
        )

    def test_dashboard_and_chat_invoice_paths(self):
        case = pack.DashboardApisTests(
            "test_auth_and_endpoints_for_procedures_ops_risks_and_auto_policy"
        )
        case.setUp()
        self.addCleanup(case.doCleanups)
        text = "Invoice: INV-12\nSupplier: Northwind\nPO: PO-1, PO-2\nCurrency: USD\nItem: SKU-A | 2 | 5.00 | 10.00\nItem: SKU-B | 1 | 3.00 | 3.00\nTotal: 13.00"
        for m in (case.mem, self.mem):
            pack._seed_po(m, "PO-1", "Northwind", "SKU-A", "2", "5.00", "USD")
            pack._seed_po(m, "PO-2", "Northwind", "SKU-B", "1", "3.00", "USD")
        endpoint = "/api/invoice-compare"
        self.assertEqual(case._req(endpoint, {"text": text})[0], 401)
        for body in (
            {"text": text},
            {"pdf": base64.b64encode(pack._minimal_pdf([text])).decode()},
        ):
            status, data = case._req(endpoint, body, token=case.token)
            self.assertEqual(status, 200, data)
            self.assertEqual(data["status"], "matched")
        turn = run_turn(
            self.b,
            "compare this invoice",
            "text",
            attachments=[
                {"name": "invoice.txt", "text": text.replace("13.00", "19.00")}
            ],
        )
        self.assertTrue(turn["private_result"])
        self.assertIn("discrepancy", turn["reply"])
        self.assertFalse(self.mem.recent_turns())


class OrderActions(unittest.TestCase):
    def test_private_mailbox_compares_several_lines(self):
        from email import policy
        from email.parser import BytesParser
        from tests import test_supplier_comparison as fixtures

        case = fixtures.SupplierComparison("test_chat_voice_and_retry")
        case.setUp()
        self.addCleanup(case.doCleanups)
        msg = BytesParser(policy=policy.default).parsebytes(case.message(ref="INV-52"))
        pack._seed_po(case.fx.memory, "PO-41", "Northwind", "A", "2", "4.00", "INR")
        pack._seed_po(case.fx.memory, "PO-42", "Northwind", "B", "1", "3.00", "INR")
        for ref, status in (("INV-52", "done"), ("INV-88", "failed")):
            msg.set_content(f"Invoice: {ref}\nSupplier: Northwind\nPO: PO-41, PO-42\nCurrency: INR\n"
                            "Item: A | 2 | 4.00\nItem: B | 1 | 3.00\nTotal: 11.00")
            case.rows = {b"10": msg.as_bytes()}
            for channel in ("voice", "text"):
                turn = case.ask(fixtures.ASK.replace("purchase order", "purchase orders"), channel=channel)
                self.assertEqual(turn["status"], status, turn)
                self.assertTrue(turn["private_result"])
                if status == "done":
                    self.assertIn("matched 2 PO", turn["reply"])
                self.assertNotIn("INV-", turn["spoken_reply"])
        self.assertFalse(case.fx.memory.recent_turns())
        case.fx.model.assert_not_called()

    def test_watcher_uses_order_totals_and_blocks_until_undo(self):
        case = test_app_watch.AppWatchTests(
            "test_sales_matches_exact_items_and_keeps_identifiers_transient"
        )
        case.setUp()
        self.addCleanup(case.doCleanups)
        m = case.m
        case.enable("orders", "stock", agents=True)
        case.data["orders"] = [
            {
                "id": 17,
                "line_items": [{"product_id": 21}],
                "currency": "USD",
                "total": "10.00",
            },
            {
                "id": 18,
                "line_items": [{"product_id": 21}],
                "currency": "USD",
                "total": "110.00",
            },
            {"id": 19, "line_items": [{"product_id": 21}]},
        ]
        auto_policy.update_policy(
            m, enabled=True, actions=sorted(auto_policy.ALLOWED_ACTIONS), max_per_day=3
        )
        for _ in range(2):
            case.advance()
            case.tick()
        policy = auto_policy.get_policy(m)
        self.assertEqual(policy["today_used"], 2, policy)
        self.assertTrue(order_actions.held(m, 17))
        self.assertFalse(order_actions.held(m, 18))
        self.assertFalse(order_actions.held(m, 19))
        self.assertIn("tracking", order_actions.show(m))
        self.assertNotIn("10.00", str(m.app_watch()))
        with patch("zeno.commerce2.set_order_status") as write:
            self.assertEqual(
                case.case.brain.handle("order set 17 completed").status, "blocked"
            )
            write.assert_not_called()
        for row in policy["log"]:
            auto_policy.undo(m, row["undo_token"])
        case.advance()
        case.tick()
        self.assertFalse(order_actions.held(m, 17))
        self.assertEqual(auto_policy.get_policy(m)["today_used"], 0)
        case.t.model.assert_not_called()
