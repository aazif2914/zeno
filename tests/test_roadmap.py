"""Isolated acceptance rehearsals with local HTTP/IMAP fixtures."""

import unittest
from unittest.mock import patch, Mock
from tests import test_app_conversation as fixtures
from zeno import scheduler, app_watch
from zeno.memory import Memory
from zeno.connect.chat import make_thread_chat


class Roadmap(unittest.TestCase):
    def test_paper_scenario_never_places_an_order(self):
        with patch("zeno.commerce2.paper_trade", side_effect=AssertionError), patch(
            "zeno.market.fetch_quote", side_effect=AssertionError
        ):
            for side, stop, target in (("long", 95, 110), ("short", 105, 90)):
                text = f"Paper scenario {side} 10 entry 100 stop {stop} target {target} fees 2 slippage 1 budget 50"
                turn = self.ask(text, channel="voice")
                self.assertEqual(turn["status"], "done")
                for value in ("stop 53.00", "target +97.00", "Over budget by 3.00"):
                    self.assertIn(value, turn["reply"])
                self.assertEqual(self.ask(text.replace(f"stop {stop}", "stop 100"))["status"], "failed")
            self.assertFalse(self.m.pending_approvals())
            self.assertFalse(self.m.recent_turns())

    def test_private_local_comparison(self):
        from zeno.conversation import run_turn

        old = dict(name="v1.txt", text="Plan\nShip Friday")
        new = dict(name="v2.txt", text="Plan\nShip Monday")
        for docs, status in (([], "clarify"), ([old], "clarify"), ([old, new], "done")):
            turn = run_turn(self.b, "Compare documents", "text", attachments=docs)
            self.assertEqual(turn["status"], status)
            self.assertTrue(turn["private_result"])
        self.assertIn("− L2  Ship Friday", turn["reply"])
        self.assertIn("+ L2  Ship Monday", turn["reply"])
        self.assertNotIn("Ship", turn["spoken_reply"])
        self.assertFalse(self.m.recent_turns())

    def test_disposable_profile_upgrade_and_sqlite_rollback(self):
        from contextlib import closing
        import sqlite3

        db = self.root / "legacy.db"
        backup = self.root / "before.db"
        restored = self.root / "restored.db"
        with closing(Memory(db)) as profile:
            profile.remember("Preferred project Atlas")
            with profile.conn:
                profile.conn.execute("DROP TABLE operation_checks")
                profile.conn.execute("DROP TABLE operator_state")
            with closing(sqlite3.connect(backup)) as snapshot:
                profile.conn.backup(snapshot)
        with closing(Memory(db)) as upgraded:
            self.assertEqual(upgraded.recall("Atlas")[0]["text"], "Preferred project Atlas")
            self.assertFalse(upgraded.automation_paused())
            upgraded.pause_automation(True)
            upgraded.remember("New project Orion")
        with closing(sqlite3.connect(backup)) as snapshot, closing(sqlite3.connect(restored)) as target:
            snapshot.backup(target)
            self.assertFalse(
                target.execute("SELECT 1 FROM sqlite_master WHERE name='operator_state'").fetchone()
            )
        with closing(Memory(restored)) as rollback:
            self.assertFalse(rollback.automation_paused())
            self.assertFalse(rollback.recall("Orion"))
            self.assertEqual(rollback.recall("Atlas")[0]["text"], "Preferred project Atlas")

    def test_revoking_capture_stops_active_watcher(self):
        from zeno import screen

        stop = Mock()
        stop.wait.side_effect = [False, False, True]
        stop.is_set.return_value = False
        settings = [dict(screen_watch=True), dict(screen_watch=False)]
        with patch.dict(screen._watch, stop=stop), patch(
            "zeno.config.companion_settings", side_effect=settings
        ), patch.object(screen, "active_window_title", return_value="Demo"), patch.object(
            screen, "_grab_small"
        ) as capture, patch.object(
            screen, "grab_png"
        ) as full:
            screen._watch_loop()
            capture.assert_called_once()
            full.assert_not_called()
            self.assertEqual(stop.wait.call_count, 2)

    def test_exam_shift_recomputes_private_revision_plan(self):
        from datetime import date, timedelta

        today = date.today()
        for chapter in ("Light", "Motion", "Heat"):
            self.b.handle("syllabus add Physics | " + chapter)
        self.b.suite.syllabus_mark("Physics", "Heat")
        self.b.suite.syllabus_add("Economics", "Private client")
        for days in (20, 8):
            self.b.handle(f"syllabus exam Physics | {today+timedelta(days=days)}")
            plan = self.ask("Revision plan for physics", channel="voice")
            self.assertIn(f"{today+timedelta(days=days//2)} · Motion", plan["reply"])
            self.assertNotIn("Heat", plan["reply"])
            self.assertNotIn("Private client", plan["reply"])
        self.assertFalse(self.m.recent_turns())

    def test_verifier_requires_changes_and_passing_tests(self):
        from zeno.self_upgrade import run_verified_self_upgrade

        root = self.root / "demo"
        tests = root / "tests"
        tests.mkdir(parents=True)
        (tests / "__init__.py").touch()

        def run(statement):
            def stub(*a, **kw):
                if statement:
                    (tests / "test_check.py").write_text(statement)
                return {"ok": True}

            return run_verified_self_upgrade("check", root, runner_fn=stub)

        self.assertFalse(run("")["ok"])
        self.assertFalse(run("pass")["ok"])
        test = "import unittest\nclass Check(unittest.TestCase):\n def test_it(self): "
        self.assertFalse(run(test + "self.fail()")["verified"])
        self.assertTrue(run(test + "self.assertTrue(True)")["verified"])

    def test_policy_revision_and_unbacked_claim(self):
        from zeno.research import answer_from_web

        old = dict(title="Returns 2023-01-01", snippet="7 days", url="https://shop.test/old")
        new = dict(
            title="Returns 2024-01-01",
            snippet="14 days. Supersedes https://shop.test/old",
            url="https://shop.test/new",
        )
        answer = Mock(return_value={"content": "14 days [S1]"})

        def lookup():
            return answer_from_web("refund policy", search=lambda *a, **kw: [old, new], answer=answer)

        self.assertIn("says it supersedes", lookup())
        self.assertNotIn("7 days", answer.call_args.args[0])
        new["url"] = "https://other.test/new"
        for claim in ["700 days [S2]", "Unknown [S3]", "Uncited answer"]:
            answer.return_value = {"content": claim}
            out = lookup()
            self.assertNotIn(claim, out)
            self.assertIn("7 days", out)

    def test_refund_and_unknown_shipping(self):
        self.case.response = lambda url: dict(
            id=17, total="105.50", currency="USD", refunds=[dict(total="-10.75")]
        )
        turn = self.ask("Margin for order 17 cost 40 fees 2")
        self.assertEqual(turn["status"], "partial")
        self.assertIn("remaining USD 94.75", turn["reply"])
        self.assertIn("shipping cost", turn["reply"])
        complete = self.ask("Margin for order 17 cost 40 shipping 6 fees 2", channel="voice")
        self.assertIn("USD 46.75", complete["reply"])
        self.assertFalse(self.m.recent_turns())

    def test_invoice_copies_and_currency_separation(self):
        def save(text):
            turn = self.ask(text)
            self.assertEqual(turn["status"], "waiting_approval", turn)
            return self.b.handle("approve " + str(turn["approval_id"]))

        prompt = "Import invoice INV-42 for Northwind total USD 250 due 2030-05-10"
        self.assertEqual(save(prompt).status, "done")
        self.assertIn("already recorded", save(prompt.lower()))
        self.assertEqual(save(prompt.replace("250", "260")).status, "failed")
        self.assertEqual(
            save(prompt.replace("USD", "EUR").replace("42", "43") + " tax 20").status, "done"
        )
        self.assertEqual(len(self.b.suite.invoice_all()), 2)
        self.assertIsNone(self.b.suite.invoice_summary()["outstanding_total"])
        forecast = self.ask("Show cash forecast")["reply"]
        self.assertIn("Tax unknown on 1", forecast)
        self.assertIn("No exchange rates", forecast)
        self.assertIn("USD 250.00", forecast)
        self.assertNotIn("500", forecast)
        self.assertFalse(self.m.recent_turns())

    def test_stale_quote_skips_paper_execution(self):
        import time
        from zeno.market import fresh_price

        q = dict(ok=True, price=120, as_of=time.time() - 301)
        self.assertIsNone(fresh_price(q))
        self.assertIsNone(fresh_price(dict(q, as_of=time.time() + 3600)))
        with patch("zeno.broker.broker_status", return_value={"configured": False}), patch(
            "zeno.market.fetch_quote", return_value=q
        ), patch("zeno.commerce2.paper_trade") as trade:
            outcome = self.b.handle("trade buy ACME 2")
            self.assertEqual(outcome.status, "failed")
            trade.assert_not_called()

    def test_meeting_moves_and_new_prep_replaces_old(self):
        import time
        from datetime import datetime, timezone

        start = int(time.time())
        self.case.fixture.workspace.return_value = "fixture"

        def schedule(offset):
            value = datetime.fromtimestamp(start + offset, timezone.utc).isoformat()
            self.case.response = lambda url: {
                "items": [{"id": "stable", "summary": "Private meeting", "start": {"dateTime": value}}]
            }

        with patch.object(app_watch, "time") as clock:
            clock.time.return_value = start
            schedule(1100)
            app_watch.update(
                self.m, "enable", revision=0, sources=["calendar"], agents=True, prepare=True
            )
            first = self.ask("Prepare my next meeting")
            schedule(950)
            app_watch.poll(self.m, force=True)
            second = self.ask("Prepare my next meeting", channel="voice")
            self.assertNotEqual(first["reply"], second["reply"])
            self.assertNotIn("Private", second["spoken_reply"])
            self.assertEqual(app_watch.status(self.m)["next"], start + 350)
            clock.time.return_value = start + 351
            app_watch.poll(self.m)
            self.assertEqual(len(self.m.pending_approvals()), 1)
            self.assertIn("preparing now", self.m.pending_approvals()[0]["detail"])
            self.assertNotIn("Private meeting", str(self.m.app_watch()))

    def test_messaging_permission_is_independent(self):
        from zeno import meta_dm

        with patch.object(meta_dm.requests, "get", return_value=Mock(status_code=403, text="secret")):
            denied = self.ask("Show Instagram conversations")
        self.assertEqual(denied["status"], "failed")
        self.assertNotIn("secret", str(denied))
        self.assertEqual(self.ask("Check my Instagram profile")["status"], "done")
        turn = self.ask("Show Instagram comments", channel="voice")
        self.assertIn("Private comment", turn["reply"])
        self.assertNotIn("Private", turn["spoken_reply"])

    def setUp(self):
        self.case = fixtures.AppTests("test_catalog_dashboard_and_voice")
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.b = self.case.brain
        self.m = self.b.memory
        self.root = self.m.db_path.parent
        self.ask = self.case.ask

    def tearDown(self):
        self.case.fixture.model.assert_not_called()

    def test_trace_last_success_survives_failure(self):
        ok = self.ask("Show recent store orders")
        self.case.fail_http = True
        failure = self.ask("Show recent store orders")
        self.assertEqual(failure["status"], "failed")
        self.assertTrue(ok["trace"]["last_success"])
        self.assertEqual(ok["trace"]["last_success"], failure["trace"]["last_success"])
        self.assertNotIn("private-provider", str(failure["trace"]))

    def test_phone_only_aggregate(self):
        dev = {"id": "a", "tier": "control"}
        with patch("zeno.providers.router.call_brain", side_effect=AssertionError):
            handler = make_thread_chat(self.m, Mock(), owner_access=lambda d: d["id"] == "a")
            self.assertIn("secured", handler(dict(dev, id="b"), "check my inbox"))
            self.assertFalse(self.case.fixture.client.uid.called)
            self.assertIn("2 unread", handler(dev, "check my inbox"))
            self.assertIn("results", handler(dev, "Show recent store orders"))
            self.case.fixture.workspace.return_value = "fixture"
            self.assertIn("Which inbox", handler(dev, "check my inbox"))
            self.assertIn("2 unread", handler(dev, "check IMAP inbox"))
            with patch("zeno.google_workspace._request", return_value={"messagesUnread": 4}):
                self.assertIn("4 unread", handler(dev, "check Workspace inbox"))
            for request in (
                "Find emails for order 17",
                "Read my mail from someone@example.org",
                "Zeno, please approve 12",
                "Import invoice 17 for Demo total USD 250 due 2030-05-10",
                "Draft email to someone@example.org | Quote | Private details",
                "Ask Sales to add a deal called Demo for 250",
                "Revision plan for Physics",
                "Margin for order 17",
                "Show cash forecast",
                "Turn on the kitchen in Home Assistant",
            ):
                self.assertIn("on the PC", handler(dev, request), request)
            self.assertFalse(self.m.pending_approvals())
            self.assertFalse(self.m.recent_turns())

    def test_pause_is_durable_and_denials_still_work(self):
        aid = self.ask("Ask Sales to create a deal named Demo for 250")["approval_id"]
        self.ask("Pause automation", channel="voice")
        other = Memory(self.m.db_path)
        self.addCleanup(other.close)
        self.assertTrue(other.automation_paused())
        with patch("zeno.workstation.due_reminders", return_value=[]), patch.object(
            other, "due_jobs", side_effect=AssertionError
        ):
            self.assertEqual(scheduler.tick(other, self.b), [])
        self.assertFalse(other.decide(aid, True))
        self.assertEqual(self.b.handle(f"approve {aid}").status, "failed")
        self.assertFalse(self.b.suite.deal_list())
        self.assertTrue(other.decide(aid, False))
        self.assertEqual(self.ask("Resume automation")["status"], "clarify")
        other.pause_automation(False)
        self.assertFalse(self.m.automation_paused())
