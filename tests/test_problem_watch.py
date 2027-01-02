"""Milestone D: proactive monitoring, flat-count changes, pause races, TZ, honest errors, and metrics."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
from threading import Event
import unittest
from unittest.mock import Mock, patch

from tests import test_app_conversation as fixtures
from zeno import (
    agent_assignments,
    app_roundup,
    app_watch as watch,
    brief,
    business_brief,
    mail_watch,
    night_prep,
    proactive_alerts,
)
from zeno.mail_conversation import result
from zeno.mail_reader import MailError


class ProblemWatchRegressionTests(unittest.TestCase):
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
            "media": {"data": [{"id": "a", "comments_count": 2}, {"id": "b", "comments_count": 1}]},
            "events": {"items": []},
            "tasks": {"items": []},
        }
        self.case.response = lambda url: self.data[url.path.rsplit("/", 1)[-1]]

    def enable(self, *keys, **kw):
        return watch.update(self.m, "enable", revision=self.m.app_watch()[0], sources=list(keys), **kw)

    def advance(self):
        self.time.time.return_value += watch.INTERVAL + 1

    def test_app_watch_flat_count_peer_stock_recovery_alerts_and_outage_stays_honest(self):
        # Poll 1: orders succeeds (1 order), stock fails -> orders has no matched digest yet.
        self.data["products"] = {}
        self.enable("orders", "stock", agents=True)
        self.assertEqual(watch.status(self.m)["failed"], ["stock"])
        # Poll 2a: stock recovers with ZERO matches/unknown -> no spurious orders alert!
        self.data["products"] = [{"id": 999}]
        self.advance()
        self.assertEqual(watch.poll(self.m), "checked")
        st0 = watch.status(self.m)
        self.assertNotIn("orders", {i["source"] for i in st0["pending"]})
        # Poll 2b: SAME order #784412 now matches out-of-stock product 21 (marker & count unchanged!).
        self.data["products"] = [{"id": 21}]
        self.advance()
        self.assertEqual(watch.poll(self.m), "checked")
        st = watch.status(self.m)
        self.assertIn("orders", {i["source"] for i in st["pending"]})
        self.assertIn("order matches", str(st["reviews"]))
        # Clear alerts, then break stock again: sales review must NOT claim confirmed matches.
        watch.update(self.m, "ack", revision=st["revision"])
        self.data["products"] = {}
        self.advance()
        watch.poll(self.m)
        st2 = watch.status(self.m)
        self.assertNotIn("order matches", str(st2["reviews"]))
        self.assertNotIn("orders", {i["source"] for i in st2["pending"]})
        # Poll 3: stock recovers with the SAME conflict -> no duplicate alert!
        self.data["products"] = [{"id": 21}]
        self.advance()
        watch.poll(self.m)
        self.assertNotIn("orders", {i["source"] for i in watch.status(self.m)["pending"]})
        # Poll 4: stock fails, then recovers with SAME order #784412 (same count & marker) missing item data (unknown 0 -> 1).
        self.data["products"] = {}
        self.advance()
        watch.poll(self.m)
        self.data["orders"] = [{"id": 784412}]
        self.data["products"] = [{"id": 21}]
        self.advance()
        watch.poll(self.m)
        st3 = watch.status(self.m)
        self.assertIn("orders", {i["source"] for i in st3["pending"]})
        self.assertNotIn("784412", str(self.m.app_watch()))

    def test_app_watch_mail_and_instagram_flat_count_swaps_and_duplicate_ids(self):
        self.t.ids = b"11 12"
        self.enable("mail", "instagram", "tasks", "calendar")
        # Flat-count swaps in mail and instagram MUST produce pending alerts.
        self.t.ids = b"12 13"
        self.data["media"] = {"data": [{"id": "a", "comments_count": 1}, {"id": "b", "comments_count": 2}]}
        self.advance()
        watch.poll(self.m)
        pending = {i["source"] for i in watch.status(self.m)["pending"]}
        self.assertIn("mail", pending)
        self.assertIn("instagram", pending)

        # Duplicate IDs must NOT inflate counts in instagram, tasks, calendar, or customers.
        five_posts = [{"id": f"p{i}", "comments_count": 1} for i in range(5)]
        self.data["media"] = {"data": five_posts}
        self.advance()
        watch.poll(self.m)
        self.assertTrue(watch.status(self.m)["counts"]["instagram"]["more"])
        self.data["media"] = {"data": [{"id": "a", "comments_count": 2}, {"id": "a", "comments_count": 2}]}
        self.data["tasks"] = {"items": [{"id": "t1", "due": "2020-01-01"}, {"id": "t1", "due": "2020-01-01"}]}
        start = datetime.fromtimestamp(self.time.time.return_value + watch.INTERVAL + 300, timezone.utc)
        self.data["events"] = {"items": [
            {"id": "e1", "start": {"dateTime": start.isoformat()}},
            {"id": "e1", "start": {"dateTime": start.isoformat()}},
        ]}
        self.advance()
        watch.poll(self.m)
        counts = watch.status(self.m)["counts"]
        self.assertEqual(counts["instagram"]["value"], 2)
        self.assertEqual(counts["tasks"]["value"], 1)
        self.assertEqual(counts["calendar"]["value"], 1)

        # IMAP UIDVALIDITY reset with identical UIDs must change marker.
        from contextlib import contextmanager
        from zeno import app_briefing, mail_reader
        self.t.ids = b"11 11 12"
        @contextmanager
        def _fake_box(epoch_bytes):
            yield (self.t.client, epoch_bytes)
        with patch.object(mail_reader, "_mailbox", side_effect=lambda _cfg: _fake_box(b"1")):
            c1, snap1 = app_briefing.unread_snapshot(self.t.cfg.return_value)
        with patch.object(mail_reader, "_mailbox", side_effect=lambda _cfg: _fake_box(b"2")):
            c2, snap2 = app_briefing.unread_snapshot(self.t.cfg.return_value)
        self.assertEqual((c1, c2), (2, 2))
        self.assertNotEqual(snap1, snap2)
        self.assertNotEqual(watch._metric(c1, snap1)["marker"], watch._metric(c2, snap2)["marker"])

        # _prepare("report") deduplicates Instagram IDs matching _measure("instagram").
        watch.update(self.m, "pause")
        self.data["media"] = {"data": [{"id": "a", "comments_count": 2}, {"id": "a", "comments_count": 2}]}
        self.enable("instagram", agents=True)
        rev_i, st_i = self.m.app_watch()
        preview, _, _ = agent_assignments._prepare(
            "marketer", "report", {"title": "IG", "action": "Check", "evidence": []}, st_i, watch._accounts()
        )
        self.assertIn("Post 1", preview)
        self.assertNotIn("Post 2", preview)
        self.assertIn("1 of 1", preview)

        # Duplicate IMAP UIDs in customers must NOT double-count.
        def mailbox(op, *args):
            if op == "search":
                return "OK", [b"11 11 12"]
            return "OK", [(b"", b"From: Ada <ada@example.org>\r\n\r\n")]

        self.t.client.uid.side_effect = mailbox
        self.data["orders"] = [{"id": 701, "billing": {"email": "ada@example.org"}}]
        hits, _, _ = watch._customer_matches(*watch._accounts()["customers"])
        self.assertEqual(len(hits), 2)

    def test_app_watch_tasks_tz_calendar_conflicts_and_unchecked_outcome(self):
        # Unchecked enabled watch must NOT return outcome="done".
        rev, _ = self.m.app_watch()
        mail_grant = watch._digest(watch._accounts()["mail"])
        self.m.save_app_watch(rev, {"grants": {"mail": mail_grant}, "next": 0, "last": {}, "pending": {}, "nights": True})
        resp = watch.conversation(self.m, "show app alerts")
        self.assertEqual(resp.status, "partial")

        # Calendar skips cancelled events, tolerates missing start, and counts overlapping timed events.
        now = 2000000000
        s1 = datetime.fromtimestamp(now + 300, timezone.utc)
        e1 = s1 + timedelta(minutes=30)
        s2 = s1 + timedelta(minutes=15)
        e2 = s1 + timedelta(minutes=45)
        self.data["events"] = {"items": [
            {"id": "c1", "start": {"dateTime": s1.isoformat()}, "end": {"dateTime": e1.isoformat()}},
            {"id": "c2", "start": {"dateTime": s2.isoformat()}, "end": {"dateTime": e2.isoformat()}},
            {"id": "c3", "status": "cancelled", "start": {"dateTime": s1.isoformat()}, "end": {"dateTime": e1.isoformat()}},
            {"id": "c4"},
        ]}
        metric = watch._measure("calendar", "tok")
        self.assertEqual(metric["value"], 2)
        self.assertEqual(metric["conflicts"], 1)

        # Back-to-back events have 0 conflicts; adding end with 0 overlaps must NOT emit a spurious alert!
        s_keep = datetime.fromtimestamp(now + 1200, timezone.utc)
        e_keep = s_keep + timedelta(minutes=30)
        self.data["events"] = {"items": [
            {"id": "c1", "start": {"dateTime": s_keep.isoformat()}},
        ]}
        watch.update(self.m, "pause")
        self.enable("calendar")
        self.data["events"] = {"items": [
            {"id": "c1", "start": {"dateTime": s_keep.isoformat()}, "end": {"dateTime": e_keep.isoformat()}},
        ]}
        self.advance()
        watch.poll(self.m)
        self.assertNotIn("calendar", {i["source"] for i in watch.status(self.m)["pending"]})
        self.assertEqual(watch.status(self.m)["counts"]["calendar"]["conflicts"], 0)
        # Back-to-back (s2 == e1) is NOT a conflict.
        s_btb = datetime.fromtimestamp(self.time.time.return_value + 300, timezone.utc)
        e_btb = s_btb + timedelta(minutes=30)
        self.data["events"] = {"items": [
            {"id": "c1", "start": {"dateTime": s_btb.isoformat()}, "end": {"dateTime": e_btb.isoformat()}},
            {"id": "c2", "start": {"dateTime": e_btb.isoformat()}, "end": {"dateTime": (e_btb + timedelta(minutes=30)).isoformat()}},
        ]}
        self.assertEqual(watch._measure("calendar", "tok")["conflicts"], 0)

        # Unchecked watch while paused notes Automation is paused.
        watch.update(self.m, "pause")
        self.m.pause_automation(True)
        rev, _ = self.m.app_watch()
        self.m.save_app_watch(rev, {"grants": {"mail": mail_grant}, "next": 0, "last": {}, "pending": {}, "nights": True})
        paused_resp = watch.conversation(self.m, "show app alerts")
        self.assertEqual(paused_resp.status, "partial")
        self.assertIn("paused", paused_resp.lower())
        self.m.pause_automation(False)

        # UTC midnight (+00:00 and Z) keep calendar date; malformed suffix raises; non-midnight converts to local TZ.
        with patch.object(watch, "_local_date", return_value=datetime(2026, 5, 2).date()):
            self.assertTrue(watch._task_is_due("2026-05-01T23:00:00Z", 2000000000))
            self.assertFalse(watch._task_is_due("2026-05-03T00:00:00.000Z", 2000000000))
            self.assertFalse(watch._task_is_due("2026-05-03T00:00:00+00:00", 2000000000))
            with self.assertRaises(ValueError):
                watch._task_is_due("2026-05-03T00:00:00GARBAGEZ", 2000000000)
            # Non-midnight fractional timestamp uses local-timezone conversion, not the UTC midnight shortcut.
            frac_expected = datetime.fromisoformat("2026-05-03T00:00:00.500Z").astimezone().date() <= datetime(2026, 5, 2).date()
            self.assertEqual(watch._task_is_due("2026-05-03T00:00:00.500Z", 2000000000), frac_expected)

    def test_pause_automation_races_and_direct_calls(self):
        # 1. app_watch.poll() paused mid-collect must abort without writing pending/reviews/assignments.
        self.enable("orders", agents=True, prepare=True)
        self.advance()
        started, release = Event(), Event()

        def slow_orders(*args):
            started.set()
            release.wait(3)
            return watch._metric(5, {1, 2, 3, 4, 5})

        with patch.object(watch, "_measure", side_effect=slow_orders), ThreadPoolExecutor(2) as pool:
            fut = pool.submit(watch.poll, self.m)
            self.assertTrue(started.wait(3))
            self.m.pause_automation(True)
            release.set()
            self.assertEqual(fut.result(), "paused")
        st = watch.status(self.m)
        self.assertFalse(st["pending"])
        self.assertFalse(st["busy"])
        self.assertFalse(self.m.assignment_history())

        # 2. agent_assignments.propose() refuses while paused.
        with self.assertRaises(watch.WatchError):
            agent_assignments.propose(self.m, "orders", "task")

        # 3. mail_watch direct calls respect pause, incl. mid-_check() on enable/poll & post-read account change.
        with self.assertRaises(MailError):
            mail_watch.update(self.m, "enable")
        self.assertIsNone(mail_watch.update(self.m, "poll"))
        self.m.pause_automation(False)
        def pause_mid_enable(*a, **kw):
            self.m.pause_automation(True)
            return {"account": "acct", "epoch": "1", "cursor": 0, "pending": 0}
        with patch.object(mail_watch, "_check", side_effect=pause_mid_enable):
            with self.assertRaises(MailError) as ctx:
                mail_watch.update(self.m, "enable")
            self.assertIn("Resume automation", str(ctx.exception))
        self.assertFalse(mail_watch.status(self.m)["enabled"])
        self.m.pause_automation(False)
        # Seed active mail_watch, then fail _check() while pausing mid-poll: must NOT bump failures/backoff.
        rev_m, _ = self.m.mail_watch()
        acct = mail_watch._account(self.t.cfg.return_value)
        self.m.save_mail_watch(rev_m, {"account": acct, "epoch": "1", "cursor": 5, "pending": 0, "next": 0, "failures": 0})
        def pause_and_fail(*a, **kw):
            self.m.pause_automation(True)
            raise OSError("network dropped")
        with patch.object(mail_watch, "_check", side_effect=pause_and_fail):
            self.assertIsNone(mail_watch.update(self.m, "poll"))
        self.assertEqual(self.m.mail_watch()[1]["failures"], 0)
        self.m.pause_automation(False)
        # Post-read account change during active poll pauses mail_watch.
        orig_cfg = dict(self.t.cfg.return_value)
        def swap_acct(*a, **kw):
            self.t.cfg.return_value["user"] = "other@example.org"
            return {"account": acct, "epoch": "1", "cursor": 6, "pending": 1}
        with patch.object(mail_watch, "_check", side_effect=swap_acct):
            st_after = mail_watch.update(self.m, "poll")
        self.assertIn("changed", st_after["issue"].lower())
        self.t.cfg.return_value = orig_cfg

        # agent_assignments.sync() still retires obsolete approvals and does NOT auto-propose while paused.
        self.m.pause_automation(True)
        with patch.object(self.m, "retire_assignments") as retire, \
                patch.object(agent_assignments, "_snapshot", return_value="snap1"), \
                patch.object(agent_assignments, "propose") as prop:
            agent_assignments.sync(self.m, 99, {"reviews": [{"agent": "sales"}], "prepare": True})
            retire.assert_called_once()
            prop.assert_not_called()
        self.m.pause_automation(False)

        # 4. business_brief.run() paused mid-collect must NOT record failure or increment attempts.
        business_brief.operate(self.m, {"action": "brief-save", "at": "08:00", "sources": ["mail.priority"]})
        prior_attempts = self.m.business_brief()[1].get("attempts", 0)
        b_started, b_release = Event(), Event()

        def slow_brief(key):
            b_started.set()
            b_release.wait(3)
            return result("ok", count=2)

        with patch.object(app_roundup, "_run", side_effect=slow_brief), ThreadPoolExecutor(2) as pool:
            fut = pool.submit(business_brief.run, self.m, manual=True, now=datetime(2026, 5, 4, 9))
            self.assertTrue(b_started.wait(3))
            self.m.pause_automation(True)
            b_release.set()
            self.assertIsNone(fut.result())
        _, b_state = self.m.business_brief()
        self.assertNotEqual(b_state.get("status"), "failed")
        self.assertNotEqual(b_state.get("status"), "running")
        self.assertEqual(b_state.get("attempts", 0), prior_attempts)
        self.assertFalse(b_state.get("notice"))

    def test_business_brief_out_of_order_manual_push_exception_and_quiet_hours(self):
        gw = self.case.brain.connect_gateway = Mock()
        gw.tls = True
        gw.companion.owner = "phone1"
        gw.registry.get.return_value = {"tier": "dangerous"}
        gw.status.return_value = {"online": ["phone1"]}
        business_brief.operate(
            self.m,
            {"action": "brief-save", "at": "08:00", "sources": ["mail.priority"], "alerts": True},
            gateway=gw,
        )
        with patch.object(app_roundup, "_run", side_effect=[result("a", count=1), result("b", count=3)]):
            self.assertEqual(business_brief.run(self.m, now=datetime(2026, 5, 4, 8)), "done")
            self.assertEqual(business_brief.run(self.m, now=datetime(2026, 5, 5, 8)), "done")
        # Manual earlier day MUST NOT roll state["day"] backward!
        self.assertIsNone(business_brief.run(self.m, manual=True, now=datetime(2026, 5, 1, 8)))
        self.assertEqual(self.m.business_brief()[1]["day"], "2026-05-05")

        # gateway.push raising MUST restore notice instead of silently dropping it.
        gw.push.side_effect = RuntimeError("socket dropped")
        self.assertFalse(business_brief.notify(self.m, gw, now=datetime(2026, 5, 5, 10)))
        self.assertEqual(self.m.business_brief()[1].get("notice"), "2026-05-05")

        # Quiet hours (23:00 with nights=True) defer push and keep notice pending.
        rev, st = self.m.business_brief()
        st["nights"] = True
        self.m.save_business_brief(rev, st)
        gw.push.side_effect = None
        gw.push.return_value = True
        self.assertFalse(business_brief.notify(self.m, gw, now=datetime(2026, 5, 5, 23)))
        self.assertEqual(self.m.business_brief()[1].get("notice"), "2026-05-05")
        self.assertTrue(business_brief.notify(self.m, gw, now=datetime(2026, 5, 6, 9)))

        # Post-read scope change during run() clears notice instead of queueing a stale failure notice.
        orig_scope = business_brief._scope
        calls = {"n": 0}
        def flip_scope(keys):
            calls["n"] += 1
            return "s1" if calls["n"] <= 1 else "s2"
        with patch.object(business_brief, "_scope", side_effect=flip_scope), \
                patch.object(app_roundup, "_run", return_value=result("x", count=1)):
            business_brief.run(self.m, manual=True, now=datetime(2026, 5, 6, 10))
        self.assertIsNone(self.m.business_brief()[1].get("notice"))
        self.assertIs(business_brief._scope, orig_scope)

    def test_unavailable_sources_never_report_all_clear(self):
        class _BrokenMem:
            def pending_actions(self):
                raise RuntimeError("db locked")

            def pending_approvals(self):
                return []

            def fact_count(self):
                return 0

            def knowledge_count(self):
                return 0

            def list_watchers(self):
                return []

        with tempfile.TemporaryDirectory() as tmp:
            al = proactive_alerts.check_alerts(data_dir=Path(tmp), memory=_BrokenMem(), today="2026-05-04")
            self.assertEqual(al["status"], "partial")
            self.assertIn("approvals", al["unavailable"])
            self.assertNotIn("All clear", al["text"])

            b_text = brief.build_briefing(_BrokenMem(), store_fn=lambda: (_ for _ in ()).throw(TimeoutError()))
            self.assertNotIn("no store alerts", b_text)
            self.assertIn("unavailable", b_text.lower())

            np = night_prep.build_night_prep(out_dir=Path(tmp), memory=_BrokenMem(), include_news=False)
            self.assertIn("approvals", np["unavailable"])
            self.assertNotIn("clean slate", np["text"].lower())
            self.assertNotIn("Nothing waiting for approval.", np["markdown"])

            class _OkMemWithBrokenSuite:
                def pending_actions(self):
                    return [{"id": 1, "summary": "Approve draft"}]
                def pending_approvals(self):
                    return []
                def fact_count(self):
                    return 0
                def knowledge_count(self):
                    return 0
                def list_watchers(self):
                    return []
            class _BrokenSuite:
                def deal_due(self, _today):
                    raise RuntimeError("crm down")
            np2 = night_prep.build_night_prep(
                out_dir=Path(tmp), memory=_OkMemWithBrokenSuite(), suite=_BrokenSuite(), include_news=False
            )
            self.assertIn("crm", np2["unavailable"])
            self.assertIn("unavailable", np2["text"].lower())
            self.assertNotIn("0 follow-up", np2["text"].lower())
            self.assertIn("## Unavailable Checks", np2["markdown"])
            self.assertIn("crm", np2["markdown"])

    def test_problem_watch_priority_labels_3day_guard_and_quality_metrics(self):
        from zeno import problem_watch

        now = datetime(2026, 5, 4, 10, 0, tzinfo=timezone.utc)
        snapshot = {
            "invoices": [{"id": "INV-9", "due_date": "2026-05-01", "amount": 500, "currency": "INR", "paid": False}],
            "calendar_events": [
                {"id": "e1", "start": "2026-05-04T11:00:00+00:00", "end": "2026-05-04T11:45:00+00:00"},
                {"id": "e2", "start": "2026-05-04T11:30:00+00:00", "end": "2026-05-04T12:00:00+00:00"},
            ],
            "inventory": [{"sku": "SKU-1", "stock": 6, "daily_sales": 2.0, "lead_time_days": 5}],
            "suppliers": [{"po": "PO-4", "expected_date": "2026-05-02", "status": "in_transit"}],
            "messages": [{"id": "msg-7", "received_at": "2026-05-03T06:00:00+00:00", "answered": False}],
            "sales_daily_3d": [10, 12, 15],
            "unavailable": ["instagram"],
        }
        report = problem_watch.evaluate_problems(snapshot, now=now)
        self.assertEqual(report["status"], "partial")
        self.assertEqual(report["unavailable"], ["instagram"])
        cats = [item["category"] for item in report["items"]]
        self.assertEqual(
            cats[:5],
            ["overdue_invoices", "calendar_conflicts", "inventory_coverage", "supplier_delays", "unanswered_messages"],
        )
        by_cat = {item["category"]: item for item in report["items"]}
        self.assertEqual(by_cat["overdue_invoices"]["kind"], "fact")
        self.assertEqual(by_cat["inventory_coverage"]["kind"], "estimate")
        self.assertEqual(by_cat["unanswered_messages"]["kind"], "rule")
        self.assertTrue(all(item["requires_review"] and item["why"] and item["next_step"] for item in report["items"]))
        trend_text = " ".join(report["observations"]).lower()
        self.assertNotIn("shortage", trend_text)
        self.assertNotIn("churn", trend_text)

        quality = problem_watch.measure_alert_quality(
            alerts=[
                {"key": "inv:INV-9", "event_at": 100, "detected_at": 160},
                {"key": "inv:INV-9", "event_at": 100, "detected_at": 190},
                {"key": "noise:1", "event_at": 200, "detected_at": 210},
            ],
            outcomes=[
                {"key": "inv:INV-9", "urgent": True},
                {"key": "sup:PO-4", "urgent": True},
                {"key": "noise:1", "urgent": False},
            ],
        )
        self.assertEqual(quality["true_positives"], 1)
        self.assertEqual(quality["misses"], 1)
        self.assertEqual(quality["false_alarms"], 1)
        self.assertEqual(quality["duplicates"], 1)
        self.assertEqual(quality["median_delay_s"], 60.0)

        # Timed due_date/expected_date convert to ref.tzinfo; duplicate event IDs don't self-conflict; bool/nan/neg rejected.
        ist = timezone(timedelta(hours=5, minutes=30))
        ist_now = datetime(2026, 5, 4, 1, 0, tzinfo=ist)
        edge = problem_watch.evaluate_problems(
            {
                "invoices": [{"id": "I1", "due_date": "2026-05-03T20:00:00+00:00", "paid": False}],
                "calendar_events": [
                    {"id": "e1", "start": "2026-05-04T11:00:00+00:00", "end": "2026-05-04T12:00:00+00:00"},
                    {"id": "e1", "start": "2026-05-04T11:00:00+00:00", "end": "2026-05-04T12:00:00+00:00"},
                ],
                "inventory": [
                    {"sku": "B1", "stock": False, "daily_sales": True, "lead_time_days": True},
                    {"sku": "N1", "stock": float("nan"), "daily_sales": 1.0, "lead_time_days": 5},
                ],
                "suppliers": [{"po": "P1", "expected_date": "2026-05-03T20:00:00+00:00", "status": "open"}],
                "sales_daily_3d": [-5, -2, -1],
            },
            now=ist_now,
        )
        self.assertEqual(edge["items"], [])
        self.assertEqual(edge["observations"], [])

        # measure_alert_quality() ignores bool and non-finite timestamps in delays.
        q_bad = problem_watch.measure_alert_quality(
            alerts=[
                {"key": "a", "event_at": False, "detected_at": True},
                {"key": "b", "event_at": float("nan"), "detected_at": 10},
                {"key": "c", "event_at": 10, "detected_at": float("inf")},
            ],
            outcomes=[{"key": "a", "urgent": True}, {"key": "b", "urgent": True}, {"key": "c", "urgent": True}],
        )
        self.assertEqual(q_bad["true_positives"], 3)
        self.assertIsNone(q_bad["median_delay_s"])
        self.assertIsNone(q_bad["max_delay_s"])


if __name__ == "__main__":
    unittest.main()
