"""Tests for workspace role modes, CRM, trading journal/risk, school/student suites, backup, and API."""
from __future__ import annotations

import json
import re
import tempfile
import time
import unittest
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from unittest import mock

from zeno import config
from zeno.backup import create_backup, export_report_markdown, list_backups, restore_backup
from zeno.brain import Brain
from zeno.chat_tools import execute_tool_call
from zeno.dashboard import serve_async
from zeno.memory import Memory
from zeno.modes import active_mode_id, parse_mode_command, set_active_mode
from zeno.profiles import create_profile, open_workspace_memory, set_active_profile, workspace_profiles
from zeno.suites import (
    WorkspaceSuite,
    attendance_summary,
    draft_circular,
    draft_lesson_plan,
    parse_cards_from_text,
    position_size,
)


class ModeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        cfg_patch = mock.patch.object(config, "CONFIG_DIR", Path(self.tmp.name) / "config")
        cfg_patch.start()
        self.addCleanup(cfg_patch.stop)

    def test_parse_natural_mode_switches(self):
        self.assertEqual(parse_mode_command("zeno business mode"), "business")
        self.assertEqual(parse_mode_command("Hey Zeno, switch to trading mode!"), "trader")
        self.assertEqual(parse_mode_command("school mode"), "school")
        self.assertEqual(parse_mode_command("student mode"), "student")
        self.assertEqual(parse_mode_command("exit mode"), "default")
        self.assertIsNone(parse_mode_command("tell me about business strategy"))

    def test_mode_persists_and_guides_brain_chat(self):
        mem = Memory(Path(self.tmp.name) / "zeno.db")
        self.addCleanup(mem.close)
        brain = Brain(mem)
        out = brain.handle("zeno business mode")
        self.assertIn("Business mode is active", out)
        self.assertEqual(active_mode_id(), "business")
        with mock.patch("zeno.brain.call_brain", return_value={"content": "Focus on margin."}) as cb:
            brain.chat("How should I grow revenue?")
        self.assertIn("BUSINESS & FOUNDER OPS", cb.call_args.kwargs["system"])
        # School mode seeds school pack cleanly
        brain.handle("school mode")
        self.assertTrue(brain.second_brain.recall("circular checklist", domain="admin"))

    def test_voice_aliases_switch_mode_and_request_one_screen_read(self):
        from zeno.conversation import run_turn

        mem = Memory(Path(self.tmp.name) / "voice-commands.db")
        self.addCleanup(mem.close)
        brain = Brain(mem)
        self.addCleanup(brain.second_brain.close)
        with mock.patch("zeno.brain.describe_screen", return_value={"text": "Sample screen text"}) as screen, \
             mock.patch("zeno.brain.call_brain") as model, mock.patch("zeno.brain.start_watch") as watch:
            mode = run_turn(brain, "Hey Zeno, trading mode", "voice")
            self.assertIn("Trader mode is active", mode["reply"])
            look = run_turn(brain, "Hey Zeno, please look through my screen?", "voice")
            self.assertEqual(look["reply"], "Sample screen text")
            screen.assert_called_once_with()
            watch.assert_not_called()
            model.assert_not_called()

    def test_workspace_switch_loads_separate_memory_and_drafts_on_restart(self):
        root = Path(self.tmp.name)
        create_profile("school-demo", label="School demo", data_dir=root)
        personal = open_workspace_memory(data_dir=root)
        personal.remember("Aster is my personal project.")
        set_active_profile("school-demo", data_dir=personal.profile_root)
        self.assertEqual(workspace_profiles(personal)["current"], "default")
        self.assertEqual(workspace_profiles(personal)["active"], "school-demo")
        personal.close()

        school = open_workspace_memory(data_dir=root)
        school_brain = Brain(school)
        # Windows runners may expose TEMP via an 8.3 alias.
        self.assertTrue(school.db_path.parent.samefile(root / "profiles" / "school-demo"))
        self.assertEqual(workspace_profiles(school)["current"], "school-demo")
        self.assertFalse(school.recall("Aster"))
        school.remember("The sample science fair is on Friday.")
        school_brain.suite.notice_save("circular", "Science fair", "Grade 10", "Starts at 10 am.")
        set_active_profile("default", data_dir=school.profile_root)
        school_brain.second_brain.close()
        school.close()

        personal = open_workspace_memory(data_dir=root)
        self.addCleanup(personal.close)
        personal_brain = Brain(personal)
        self.addCleanup(personal_brain.second_brain.close)
        self.assertTrue(personal.recall("Aster"))
        self.assertFalse(personal.recall("science fair"))
        self.assertEqual(personal_brain.suite.notice_list(), [])


class SuiteUnitTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.suite = WorkspaceSuite(Path(self.tmp.name) / "suite.sqlite3")

    def test_crm_pipeline(self):
        did = self.suite.deal_add("Pilot Deal", "Apex School", 2500, "2026-01-01", "Send proposal")
        self.assertEqual(self.suite.deal_summary()["open_value"], 2500.0)
        self.assertEqual(len(self.suite.deal_due(today="2026-12-19")), 1)
        self.assertTrue(self.suite.deal_update_stage(did, "won"))
        self.assertEqual(self.suite.deal_summary()["won_value"], 2500.0)
        self.assertEqual(self.suite.deal_summary()["open_value"], 0.0)
        for i in range(201):
            self.suite.deal_add(f"Sample deal {i}", value=5)
        self.assertEqual(self.suite.deal_summary()["total"], 202)
        self.assertEqual(self.suite.deal_summary()["open_value"], 1005.0)

    def test_position_size_and_trade_journal(self):
        sized = position_size(10000, 1.0, 100, 95, target=115)
        self.assertTrue(sized["ok"])
        self.assertEqual(sized["risk_amount"], 100.0)
        self.assertEqual(sized["units"], 20.0)
        self.assertEqual(sized["risk_reward"], 3.0)
        self.assertFalse(position_size(10000, 1.0, 100, 100)["ok"])
        self.assertFalse(position_size(10000, 1.0, 100, 95, target=90)["ok"])
        self.assertFalse(position_size(10000, 1.0, float("nan"), 95)["ok"])
        self.assertEqual(position_size(10000, 1.0, 100, 105, target=85)["risk_reward"], 3.0)

        tid = self.suite.journal_log("BTC", "long", 100, 95, 2, target=115, strategy="ORB")
        closed = self.suite.journal_close(tid, 110)
        self.assertEqual(closed["pnl"], 20.0)
        self.assertIsNone(self.suite.journal_stats()["profit_factor"])
        json.dumps(self.suite.journal_stats(), allow_nan=False)
        with self.assertRaisesRegex(ValueError, "already closed"):
            self.suite.journal_close(tid, 99)
        self.assertEqual(self.suite.journal_stats()["net_pnl"], 20.0)
        tid2 = self.suite.journal_log("ETH", "short", 50, 55, 2)
        self.suite.journal_close(tid2, 55)
        stats = self.suite.journal_stats()
        self.assertEqual(stats["win_rate_pct"], 50.0)
        self.assertEqual(stats["net_pnl"], 10.0)
        self.assertEqual(stats["profit_factor"], 2.0)

    def test_school_circular_lesson_and_attendance(self):
        circ = draft_circular("Science Fair", "All Parents", "Held Friday at 10 AM.")
        nid = self.suite.notice_save("circular", "Science Fair", "All Parents", circ)
        self.assertTrue(self.suite.notice_set_status(nid, "approved"))
        self.assertEqual(self.suite.notice_list()[0]["status"], "approved")
        plan = draft_lesson_plan("Physics", "Kinematics", "10", 45)
        self.assertIn("45 minutes", plan)
        for duration in (15, 45, 180):
            plan = draft_lesson_plan("Physics", "Kinematics", "10", duration)
            self.assertEqual(sum(map(int, re.findall(r"\((\d+) min\)", plan))), duration)
        att = attendance_summary("Name,Status\nAlice,P\nBob,A\nCara,L\nDan,P\nIncomplete row")
        self.assertTrue(att["ok"])
        self.assertEqual((att["present"], att["absent"], att["late"]), (2, 1, 1))
        self.assertEqual(att["absent_names"], ["Bob"])
        self.assertEqual(att["ignored"], 1)

    def test_student_flashcards_leitner_and_assignments(self):
        cid = self.suite.card_add("Chemistry", "Symbol for Gold?", "Au")
        self.assertEqual(len(self.suite.card_due(now=10000000000.0)), 1)
        up = self.suite.card_review(cid, True, now=1000.0)
        self.assertEqual(up["box"], 2)
        self.assertGreater(up["next_review_at"], 1000.0 + 2 * 86400)
        down = self.suite.card_review(cid, False, now=2000.0)
        self.assertEqual(down["box"], 1)
        pairs = parse_cards_from_text("Q: What is force?\nA: Mass times acceleration.\nInertia: Resistance to motion change.")
        self.assertEqual(len(pairs), 2)
        aid = self.suite.assignment_add("Math", "Calculus Mock Exam", "2026-12-25", "high")
        self.assertEqual(len(self.suite.assignment_list()), 1)
        self.assertTrue(self.suite.assignment_done(aid))
        self.assertEqual(len(self.suite.assignment_list()), 0)


class BackupAndReportTests(unittest.TestCase):
    def test_backup_restore_and_path_traversal_blocked(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            data_dir = Path(td)
            mem = Memory(data_dir / "zeno.db")
            mem.remember("Keep this note", source="boss")
            mem.close()
            brain_mem = Memory(data_dir / "zeno.db")
            brain = Brain(brain_mem)
            brain.second_brain.save("trading", "Saved Rule", "Risk 1% max.")
            brain.suite.deal_add("Test Co", "Test", 500)
            brain_mem.close()

            bk = create_backup(data_dir)
            self.assertTrue(bk["ok"])
            self.assertIn("zeno.db", bk["files"])
            self.assertIn("domain_brain.sqlite3", bk["files"])
            self.assertIn("workspace_suite.sqlite3", bk["files"])
            self.assertEqual(len(list_backups(data_dir)), 1)

            # Reject traversal filename
            self.assertFalse(restore_backup("../evil.zip", data_dir)["ok"])

            # Reject archive with unexpected file
            bad = data_dir / "backups" / "bad.zip"
            with zipfile.ZipFile(bad, "w") as zf:
                zf.writestr("manifest.json", json.dumps({"format": "zeno-backup-v1"}))
                zf.writestr("../../evil.txt", "nope")
            self.assertFalse(restore_backup("bad.zip", data_dir)["ok"])

            # Restore genuine archive cleanly
            (data_dir / "domain_brain.sqlite3").unlink()
            res = restore_backup(bk["name"], data_dir)
            self.assertTrue(res["ok"])
            self.assertTrue((data_dir / "domain_brain.sqlite3").is_file())

    def test_report_export_writes_markdown(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            res = export_report_markdown("Weekly Business", "- Revenue steady.", out_dir=Path(td))
            self.assertTrue(res["ok"])
            self.assertIn("Weekly Business", Path(res["path"]).read_text(encoding="utf-8"))


class ToolsAndDashboardApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        cfg_patch = mock.patch.object(config, "CONFIG_DIR", Path(self.tmp.name) / "config")
        cfg_patch.start()
        self.addCleanup(cfg_patch.stop)
        self.mem = Memory(Path(self.tmp.name) / "zeno.db")
        self.addCleanup(self.mem.close)
        self.brain = Brain(self.mem)

    def test_suite_chat_tools(self):
        self.assertIn("Business mode", execute_tool_call(self.brain, "switch_mode", {"mode": "business"}))
        self.assertIn("Deal #", execute_tool_call(self.brain, "crm_add_deal", {"name": "School A", "value": 1200}))
        self.assertIn("1200", execute_tool_call(self.brain, "crm_pipeline", {}))
        self.assertIn("Long size", execute_tool_call(self.brain, "position_size", {"account": 5000, "risk_pct": 1, "entry": 50, "stop": 45, "target": 60}))
        self.assertIn("Saved draft circular", execute_tool_call(self.brain, "school_draft", {"kind": "circular", "title": "Holiday", "audience": "All", "body": "Closed Monday."}))
        self.assertIn("Flashcard #", execute_tool_call(self.brain, "study_cards", {"action": "add", "subject": "Bio", "question": "Powerhouse?", "answer": "Mitochondria"}))
        self.assertIn("Report saved", execute_tool_call(self.brain, "export_report", {"section": "business"}))

    def test_dashboard_endpoints_require_token_and_work(self):
        server = serve_async(self.brain, port=0)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_port}"
        html = urllib.request.urlopen(base + "/legacy").read().decode("utf-8")
        self.assertIn('id="view-modes"', html)
        marker = 'name="zeno-token" content="'
        token = html.split(marker, 1)[1].split('"', 1)[0]

        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(base + "/api/mode")
        self.assertEqual(ctx.exception.code, 401)

        req = urllib.request.Request(
            base + "/api/mode",
            data=json.dumps({"mode": "trader"}).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-Zeno-Token": token},
            method="POST",
        )
        res = json.loads(urllib.request.urlopen(req).read().decode("utf-8"))
        self.assertEqual(res["active"], "trader")

        sreq = urllib.request.Request(base + "/api/suite", headers={"X-Zeno-Token": token})
        suite_data = json.loads(urllib.request.urlopen(sreq).read().decode("utf-8"))
        self.assertEqual(suite_data["mode"], "trader")

        def post(path, values):
            request = urllib.request.Request(
                base + path,
                data=json.dumps(values).encode("utf-8"),
                headers={"Content-Type": "application/json", "X-Zeno-Token": token},
                method="POST",
            )
            with urllib.request.urlopen(request) as response:
                return json.load(response)

        draft = post("/api/suite/notice", {
            "kind": "lesson", "title": "Refraction", "body": "Physics", "duration": 15,
        })
        self.assertIn("15 minutes", draft["body"])
        self.assertEqual(self.brain.suite.notice_list()[0]["body"], draft["body"])
        attendance = post("/api/suite/attendance", {"records": "Sample A,P\nSample B,A\nIncomplete"})
        self.assertEqual((attendance["present"], attendance["absent"], attendance["ignored"]), (1, 1, 1))
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            post("/api/suite/notice", {"kind": "lesson", "title": "Refraction", "body": "Physics", "duration": 5})
        self.assertEqual(ctx.exception.code, 400)

        margin = post("/api/suite/calculate", {"kind": "profit", "cost": 20, "price": 40, "fees": 3, "shipping": 2})
        self.assertEqual((margin["margin"], margin["margin_pct"], margin["breakeven_price"]), (15, 37.5, 25))
        ads = post("/api/suite/calculate", {"kind": "ads", "budget": 100, "cpc": 0.5, "ctr_pct": 2})
        self.assertEqual((ads["est_clicks"], ads["est_impressions"]), (200, 10000))
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            post("/api/suite/calculate", {"kind": "ads", "budget": 100, "cpc": 0})
        self.assertEqual(ctx.exception.code, 400)
        self.assertEqual(self.brain.handle("profit -20 40").status, "failed")
        with mock.patch("zeno.broker.broker_status", return_value={"configured": False}), \
             mock.patch("zeno.market.fetch_quote", return_value={"ok": True, "price": 100, "as_of": time.time()}), \
             mock.patch("zeno.commerce2.paper_trade", return_value={"ok": False, "detail": "insufficient paper cash"}):
            reply = self.brain.handle("trade buy ACME 150")
        self.assertEqual(reply.status, "failed")
        self.assertIn("insufficient paper cash", reply)

        store_req = urllib.request.Request(base + "/api/suite/store", headers={"X-Zeno-Token": token})
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(store_req)
        self.assertEqual(ctx.exception.code, 409)
        with mock.patch("zeno.ecommerce.store_connection", return_value={"configured": True}), \
             mock.patch("zeno.ecommerce.woo_request", side_effect=[[{"id": 1}], [{"id": 2}]]) as woo:
            with urllib.request.urlopen(store_req) as store_response:
                self.assertEqual(json.load(store_response), {"ok": True, "processing_orders": 1, "out_of_stock": 1})
            woo.assert_called_with("products?per_page=20&stock_status=outofstock")
        with mock.patch("zeno.ecommerce.store_connection", return_value={"configured": True}), \
             mock.patch("zeno.ecommerce.woo_request", side_effect=[[], {"code": "invalid"}]):
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(store_req)
            self.assertEqual(ctx.exception.code, 502)


if __name__ == "__main__":
    unittest.main()
