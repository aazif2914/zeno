"""Milestone H: atomic SQLite pause guards, per-alert dismiss/snooze, conflict surfacing,
business_brief nights toggle, proactive_alerts problem_watch wiring, and desktop_lessons isolation.
"""

from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

import requests

from tests import test_app_conversation as fixtures
from zeno import (
    app_agents,
    app_watch as watch,
    business_brief,
    dashboard,
    mail_watch,
    proactive_alerts,
)
from zeno.memory import Memory


class LocalHardeningTests(unittest.TestCase):
    def setUp(self):
        self.case = fixtures.AppTests("test_catalog_dashboard_and_voice")
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.t = self.case.fixture
        self.m = self.t.memory
        self.t.workspace.return_value = "fixture"
        self.time = self.enterContext(patch.object(watch, "time"))
        self.time.time.return_value = 2000000000
        self.data = {
            "orders": [{"id": 784412, "line_items": [{"product_id": 21}]}],
            "products": [{"id": 21}],
            "media": {"data": [{"id": "a", "comments_count": 1}]},
            "events": {"items": []},
            "tasks": {"items": []},
        }
        self.case.response = lambda url: self.data[url.path.rsplit("/", 1)[-1]]

    def enable(self, *keys, **kw):
        return watch.update(self.m, "enable", revision=self.m.app_watch()[0], sources=list(keys), **kw)

    def advance(self, seconds=None):
        self.time.time.return_value += (watch.INTERVAL + 1) if seconds is None else seconds

    def test_atomic_require_unpaused_inside_sqlite_transactions(self):
        self.m.pause_automation(True)
        # Default (require_unpaused=False) still allows cleanup writes while paused.
        self.assertTrue(self.m.save_app_watch(0, {"issue": "paused"}, require_unpaused=False))
        rev_a, _ = self.m.app_watch()
        self.assertFalse(self.m.save_app_watch(rev_a, {"issue": "overwrite"}, require_unpaused=True))
        self.assertEqual(self.m.app_watch()[1]["issue"], "paused")

        self.assertFalse(self.m.save_business_brief(0, {"at": "08:00"}, require_unpaused=True))
        self.assertEqual(self.m.business_brief(), (0, {}))

        self.assertFalse(self.m.save_mail_watch(0, {"account": "a"}, require_unpaused=True))
        self.assertEqual(self.m.mail_watch(), (0, {}))

        with self.assertRaises(watch.WatchError):
            self.m.request_assignment(
                rev_a, "case-1", "sales", "task", "Preview", {"x": 1}, 2000001000, require_unpaused=True
            )
        self.assertFalse(self.m.pending_approvals())

        # return_status=True distinguishes 'paused' from 'conflict' atomically inside SQLite.
        self.m.pause_automation(True)
        self.assertEqual(self.m.save_app_watch(rev_a, {"issue": "x"}, require_unpaused=True, return_status=True), "paused")
        self.assertEqual(self.m.save_app_watch(999, {"issue": "x"}, require_unpaused=True, return_status=True), "paused")
        self.m.pause_automation(False)
        self.assertEqual(self.m.save_app_watch(999, {"issue": "x"}, require_unpaused=True, return_status=True), "conflict")

        # Once resumed, atomic writes succeed cleanly.
        self.m.pause_automation(False)
        self.assertTrue(self.m.save_business_brief(0, {"at": "08:00"}, require_unpaused=True))
        self.assertTrue(self.m.save_mail_watch(0, {"account": "a"}, require_unpaused=True))
        aid, st = self.m.request_assignment(
            rev_a, "case-1", "sales", "task", "Preview", {"x": 1}, 2000001000, require_unpaused=True
        )
        self.assertEqual(st, "pending")
        self.assertGreater(aid, 0)

    def test_app_watch_per_alert_dismiss_and_snooze_preserve_p0_stock_conflict(self):
        # Enable auto-prepare so dismiss retires marketer's pending assignment while preserving P0 sales assignment.
        self.enable("orders", "stock", "instagram", agents=True, prepare=True)
        # Trigger both a P0 stock conflict (count 1 -> 2, order matches product 21) and Instagram comments.
        self.data["orders"].append({"id": 784500, "line_items": [{"product_id": 22}]})
        self.data["media"] = {"data": [{"id": "a", "comments_count": 5}]}
        self.advance()
        watch.poll(self.m)
        st = watch.status(self.m)
        self.assertTrue({"orders", "instagram"} <= {i["source"] for i in st["pending"]})
        self.assertIn("sales", [r["agent"] for r in st["reviews"]])
        pending_roles = {a["role"] for a in self.m.assignment_history() if a["status"] == "pending"}
        self.assertTrue({"sales", "marketer"} <= pending_roles)

        # Dismissing Instagram clears ONLY instagram & retires marketer task; orders & sales P0 remain pending.
        st_after = watch.update(self.m, "dismiss", revision=st["revision"], source="instagram")
        self.assertNotIn("instagram", {i["source"] for i in st_after["pending"]})
        self.assertIn("orders", {i["source"] for i in st_after["pending"]})
        self.assertIn("sales", [r["agent"] for r in st_after["reviews"]])
        self.assertNotIn("marketer", [r["agent"] for r in st_after["reviews"]])
        roles_after = {a["role"] for a in self.m.assignment_history() if a["status"] == "pending"}
        self.assertIn("sales", roles_after)
        self.assertNotIn("marketer", roles_after)

        # Same unchanged Instagram count must stay cleared on next poll.
        self.advance()
        watch.poll(self.m)
        self.assertNotIn("instagram", {i["source"] for i in watch.status(self.m)["pending"]})

        # Invalid source / unselected source / bad snooze duration (incl. bool & float) rejected cleanly.
        cur_rev = watch.status(self.m)["revision"]
        with self.assertRaises(watch.WatchError):
            watch.update(self.m, "dismiss", revision=cur_rev, source="nonexistent")
        with self.assertRaises(watch.WatchError):
            watch.update(self.m, "dismiss", revision=cur_rev, source="mail")
        with self.assertRaises(watch.WatchError):
            watch.update(self.m, "snooze", revision=cur_rev, source="instagram", minutes=2000)
        with self.assertRaises(watch.WatchError):
            watch.update(self.m, "snooze", revision=cur_rev, source="instagram", minutes=0)
        with self.assertRaises(watch.WatchError):
            watch.update(self.m, "snooze", revision=cur_rev, source="instagram", minutes=True)
        with self.assertRaises(watch.WatchError):
            watch.update(self.m, "snooze", revision=cur_rev, source="instagram", minutes=10.5)

        # Snooze instagram for 60 min; a new comment arrives -> suppressed from notice & spoken summary until expiry.
        st_snz = watch.update(self.m, "snooze", revision=cur_rev, source="instagram", minutes=60)
        self.assertIn("instagram", st_snz["snoozed"])
        watch.update(self.m, "dismiss", revision=st_snz["revision"], source="orders")
        watch.update(self.m, "dismiss", revision=watch.status(self.m)["revision"], source="stock")
        self.data["media"] = {"data": [{"id": "a", "comments_count": 9}]}
        self.advance()
        watch.poll(self.m)
        st_mid = watch.status(self.m)
        self.assertIn("instagram", {i["source"] for i in st_mid["pending"]})
        self.assertIsNone(st_mid["notice"])
        self.assertIn("snoozed", watch.conversation(self.m, "show app alerts").spoken.lower())

        # Advancing past snooze expiry restores notice on read AND on next poll!
        self.advance(3700)
        self.assertIsNotNone(watch.status(self.m)["notice"])
        watch.poll(self.m)
        self.assertIsNotNone(self.m.app_watch()[1]["notice"])
        # Re-snooze and test HTTP /api/app-watch unsnooze restores notice cleanly.
        st_resnz = watch.update(self.m, "snooze", revision=watch.status(self.m)["revision"], source="instagram", minutes=60)
        self.assertIsNone(st_resnz["notice"])

        server = dashboard.serve_async(self.case.brain, port=0)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        root = "http://127.0.0.1:" + str(server.server_port)
        token = re.search('name="zeno-token" content="([^"]+)"', requests.get(root, timeout=5).text)[1]
        resp = requests.post(
            root + "/api/app-watch",
            headers={"X-Zeno-Token": token},
            json={"action": "unsnooze", "revision": st_resnz["revision"], "source": "instagram"},
            timeout=5,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn("instagram", resp.json()["snoozed"])
        self.assertIsNotNone(resp.json()["notice"])

    def test_app_watch_calendar_conflict_visibility_in_change_line_and_agent_evidence(self):
        now = self.time.time.return_value
        s1 = datetime.fromtimestamp(now + 1200, timezone.utc)
        e1 = s1 + timedelta(minutes=30)
        s2 = s1 + timedelta(minutes=15)
        e2_long = s1 + timedelta(minutes=45)
        self.data["events"] = {
            "items": [
                {"id": "c1", "start": {"dateTime": s1.isoformat()}, "end": {"dateTime": e1.isoformat()}},
                {"id": "c2", "start": {"dateTime": s2.isoformat()}},
            ]
        }
        self.enable("calendar", agents=True)
        # Pure end-only transition (0 -> 1 overlap) keeping identical id/start marker and count 2 -> 2!
        self.data["events"]["items"][1]["end"] = {"dateTime": e2_long.isoformat()}
        self.advance()
        watch.poll(self.m)
        st = watch.status(self.m)
        item = next(i for i in st["pending"] if i["source"] == "calendar")
        self.assertEqual(item.get("conflicts"), 1)
        self.assertIn("overlapping", watch._change_line(item).lower())
        _, raw_state = self.m.app_watch()
        review = app_agents.review("operator", raw_state["pending"], raw_state["last"], [])
        self.assertIn("overlapping", str(review["evidence"]).lower())

        # Pure disappearance transition (1 -> absent) when end timestamps are removed.
        watch.update(self.m, "dismiss", revision=st["revision"], source="calendar")
        st_sim = {
            "last": {"calendar": {"value": 2, "marker": "m", "more": False, "starts": [100, 200], "prepare": [], "conflicts": 1, "conflict_digest": "d1"}},
            "pending": {},
            "failed": [],
        }
        watch._apply(
            st_sim,
            {"calendar": {"value": 2, "marker": "m", "more": False, "starts": [100, 200], "prepare": []}},
            [],
            2000001000,
        )
        self.assertIn("calendar", st_sim["pending"])

    def test_business_brief_nights_configurable_and_preserved_across_source_change(self):
        info = business_brief.operate(
            self.m,
            {"action": "brief-save", "at": "08:00", "sources": ["mail.priority"], "nights": True},
        )
        self.assertTrue(info["schedule"]["nights"])
        # Changing sources without specifying nights keeps nights=True.
        info2 = business_brief.operate(
            self.m,
            {"action": "brief-save", "at": "08:30", "sources": ["woocommerce.processing"]},
        )
        self.assertTrue(info2["schedule"]["nights"])
        info3 = business_brief.operate(
            self.m,
            {"action": "brief-save", "at": "08:30", "sources": ["woocommerce.processing"], "nights": False},
        )
        self.assertFalse(info3["schedule"]["nights"])
        with self.assertRaises(ValueError):
            business_brief.operate(
                self.m,
                {"action": "brief-save", "at": "08:30", "sources": ["mail.priority"], "nights": "yes"},
            )

    def test_proactive_alerts_wires_problem_watch_snapshot(self):
        snap = {
            "invoices": [{"id": "INV-12", "due_date": "2026-05-01", "paid": False}],
            "inventory": [{"sku": "SKU-9", "stock": 4, "daily_sales": 2.0, "lead_time_days": 5}],
            "messages": [{"id": "m-15h", "received_at": "2026-05-03T18:00:00+00:00", "answered": False}],
            "unavailable": ["instagram"],
        }
        early_now = datetime(2026, 5, 4, 9, 0, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as tmp:
            res = proactive_alerts.check_alerts(
                data_dir=Path(tmp),
                today="2026-05-04",
                now=early_now,
                problems_snapshot=snap,
            )
            self.assertEqual(res["status"], "partial")
            self.assertIn("instagram", res["unavailable"])
            self.assertNotIn("All clear", res["text"])
            self.assertIn("[fact]", res["text"])
            self.assertIn("[estimate]", res["text"])
            self.assertNotIn("m-15h", res["text"])  # 15h old must NOT trigger 24h threshold!
            self.assertEqual(res["problems"]["items"][0]["record_id"], "INV-12")

            # Empty items + unavailable source still refuses "All clear"; malformed snapshot is caught safely.
            res2 = proactive_alerts.check_alerts(
                data_dir=Path(tmp), today="2026-05-04", now=early_now, problems_snapshot={"unavailable": ["mail"]}
            )
            self.assertEqual(res2["status"], "partial")
            self.assertNotIn("All clear", res2["text"])

            res3 = proactive_alerts.check_alerts(
                data_dir=Path(tmp), today="not-a-date", problems_snapshot={}
            )
            self.assertEqual(res3["status"], "partial")
            self.assertIn("problems", res3["unavailable"])

        # Legacy 2-column desktop_lessons table migrates safely preserving rows under workspace=''!
        import sqlite3
        td_leg = tempfile.TemporaryDirectory()
        self.addCleanup(td_leg.cleanup)
        leg_db = Path(td_leg.name) / "legacy.db"
        raw = sqlite3.connect(leg_db)
        raw.execute("CREATE TABLE desktop_lessons (scope TEXT PRIMARY KEY, button TEXT NOT NULL)")
        raw.execute("INSERT INTO desktop_lessons VALUES ('old-scope', 'OldButton')")
        raw.commit()
        raw.close()
        m_leg = Memory(leg_db)
        self.addCleanup(m_leg.close)
        cols = {row["name"] for row in m_leg.conn.execute("PRAGMA table_info(desktop_lessons)")}
        self.assertIn("workspace", cols)
        self.assertIsNone(m_leg.desktop_lesson("old-scope"))

        # Same scope written in both workspaces stays isolated across reads and forget_desktop_lessons().
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        db = Path(td.name) / "shared.db"
        m1 = Memory(db)
        m2 = Memory(db)
        self.addCleanup(m2.close)
        self.addCleanup(m1.close)
        m1.workspace_slug = "shop-a"
        m2.workspace_slug = "shop-b"
        m1.desktop_lesson("same-scope", "ButtonA")
        m2.desktop_lesson("same-scope", "ButtonB")
        self.assertEqual(m1.desktop_lesson("same-scope"), "ButtonA")
        self.assertEqual(m2.desktop_lesson("same-scope"), "ButtonB")
        m1.forget_desktop_lessons()
        self.assertIsNone(m1.desktop_lesson("same-scope"))
        self.assertEqual(m2.desktop_lesson("same-scope"), "ButtonB")


if __name__ == "__main__":
    unittest.main()
