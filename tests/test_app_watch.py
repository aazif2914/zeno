"""Scheduler, local HTTP and conversation checks. All accounts and devices are synthetic."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import re
from threading import Event
import unittest
from unittest.mock import patch

import requests

from tests import test_app_conversation as fixtures
from zeno import app_watch as watch, dashboard, scheduler
from zeno.memory import Memory


class AppWatchTests(unittest.TestCase):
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
            "orders": [{"id": 17}],
            "products": [{"id": 21}],
            "media": {"data": [{"id": "a", "comments_count": 1}]},
            "events": {"items": []},
            "tasks": {"items": []},
        }
        self.case.response = lambda url: self.data[url.path.rsplit("/", 1)[-1]]

    def tearDown(self):
        self.t.model.assert_not_called()
        self.assertFalse(self.m.recent_turns())

    def enable(self, *keys, **kw):
        return watch.update(self.m, "enable", revision=self.m.app_watch()[0], sources=list(keys), **kw)

    def advance(self):
        self.time.time.return_value += watch.INTERVAL + 1

    def tick(self):
        with patch("zeno.automation.check_rules", return_value=[]), patch(
            "zeno.automation.morning_due", return_value=False
        ), patch("zeno.automation.consolidation_due", return_value=False), patch(
            "zeno.workstation.due_reminders", return_value=[]
        ):
            return scheduler.tick(self.m, self.case.brain)

    def test_baseline_restart_change_replay_ack_and_stale_revision(self):
        self.assertFalse(watch.status(self.m)["enabled"])
        self.assertEqual(self.tick(), [])
        self.assertFalse(self.case.calls)
        state = self.enable(*(key for key in watch.LABELS if key != "customers"))
        self.assertFalse(state["pending"])
        self.assertFalse(state["failed"])
        self.assertEqual(len(state["counts"]), 6)
        self.assertEqual(self.tick(), [])
        self.t.ids = b"11 12 13"
        self.data["orders"] = [{"id": 23}]
        start = datetime.fromtimestamp(self.time.time.return_value + watch.INTERVAL + 900, timezone.utc)
        self.data["events"] = {
            "items": [{"id": "private-event", "start": {"dateTime": start.isoformat()}}]
        }
        self.data["tasks"] = {"items": [{"id": "private-task", "due": "2020-01-01"}]}
        self.advance()
        self.assertIn({"app_watch": "checked"}, self.tick())
        s = watch.status(self.m)
        self.assertEqual({i["source"] for i in s["pending"]}, {"orders", "mail", "calendar", "tasks"})
        self.assertNotIn("private-", str(self.m.app_watch()))
        self.assertNotIn("fixture", str(self.m.app_watch()))
        with self.assertRaises(watch.WatchError):
            watch.update(self.m, "ack", revision=state["revision"])
        reopened = Memory(self.t.path)
        self.addCleanup(reopened.close)
        self.advance()
        watch.poll(reopened)
        current = watch.status(reopened)
        self.assertEqual(current["notice"], s["notice"])
        self.assertEqual(current["pending"], s["pending"])
        self.assertIn("The count is still 1.", self.case.ask("Show app alerts")["reply"])
        self.assertFalse(watch.update(self.m, "ack", revision=current["revision"])["pending"])
        self.assertTrue(all(call[0] == "GET" for call in self.case.calls))

    def test_failed_first_check_outage_recovers_only_new_changes(self):
        self.case.fail_http = True
        s = self.enable("orders", "mail")
        self.assertEqual(s["failed"], ["orders"])
        self.assertNotIn("orders", s["counts"])
        self.case.fail_http = False
        self.advance()
        self.assertEqual(watch.poll(self.m), "checked")
        self.assertFalse(watch.status(self.m)["pending"])
        self.case.fail_http = True
        self.advance()
        self.assertEqual(watch.poll(self.m), "partial")
        self.assertEqual(watch.status(self.m)["counts"]["orders"]["value"], 1)
        self.case.fail_http = False
        self.data["orders"] = []
        self.advance()
        watch.poll(self.m)
        self.assertEqual(watch.status(self.m)["pending"][0]["value"], 0)
        self.assertNotIn("private-provider-error", str(self.m.app_watch()))

    def test_single_claim_pause_during_read_and_account_change(self):
        self.enable("orders")
        self.advance()
        started, release = Event(), Event()

        def slow(*args):
            started.set()
            release.wait(5)
            return watch._metric(7)

        with patch.object(watch, "_measure", side_effect=slow) as read, ThreadPoolExecutor(2) as pool:
            pending = pool.submit(watch.poll, self.m)
            try:
                self.assertTrue(started.wait(3))
                self.assertIsNone(watch.poll(self.m))
                self.assertEqual(read.call_count, 1)
                self.assertFalse(watch.update(self.m, "pause")["enabled"])
            finally:
                release.set()
            self.assertEqual(pending.result(), "superseded")
        self.assertFalse(watch.status(self.m)["pending"])
        self.enable("mail")
        self.t.cfg.return_value["user"] = "changed"
        self.advance()
        self.assertEqual(watch.poll(self.m), "paused")
        self.assertFalse(watch.status(self.m)["enabled"])

    def test_opt_in_agent_scope_combined_priority_and_paused_role(self):
        from zeno import agents

        self.enable("mail", "tasks", "orders", "stock", "instagram", agents=True)
        self.data["orders"].append({"id": 42})
        self.data["tasks"]["items"].append(dict(id="task-1", due="2020-01-01"))
        self.t.ids = b"11 12 13"
        self.data["media"]["data"][0]["comments_count"] = 7
        self.advance()
        self.tick()
        view = watch.status(self.m)
        self.assertEqual([r["agent"] for r in view["reviews"]], ["sales", "operator", "marketer"])
        sales, ops, marketing = view["reviews"]
        self.assertIn("stock", sales["title"])
        self.assertEqual(set(sales["tools_used"]), {"monitor.orders", "monitor.stock"})
        self.assertEqual(set(ops["tools_used"]), {"monitor.tasks", "monitor.mail"})
        self.assertEqual(marketing["tools_used"], ["monitor.instagram"])
        self.assertIn(
            "fulfillment", self.case.ask("show agent reviews", channel="voice")["spoken_reply"]
        )
        self.assertFalse(self.m.pending_approvals())
        agents.set_agent_enabled("sales", False, data_dir=self.t.path.parent)
        self.advance()
        self.tick()
        self.assertNotIn("sales", [r["agent"] for r in watch.status(self.m)["reviews"]])
        self.case.fail_http = True
        self.advance()
        self.tick()
        reviews = watch.status(self.m)["reviews"]
        self.assertEqual(reviews[0]["agent"], "guardian")
        self.assertNotIn("marketer", [r["agent"] for r in reviews])
        self.assertNotIn("monitor.orders", str(reviews))
        self.assertTrue(all(method == "GET" for method, _, _ in self.case.calls))

    def test_customer_matches_ignore_display_names_and_keep_addresses_local(self):
        def mailbox(op, *args):
            if op == "search":
                self.assertEqual(args, (None, "UNSEEN"))
                return "OK", [self.t.ids]
            self.assertEqual(op, "fetch")
            uid, fields = args
            self.assertEqual(fields, "(BODY.PEEK[HEADER.FIELDS (FROM)])")
            sender = (
                b'"ada@example.org" <other@example.org>' if uid == b"11" else b"Ada <Ada@example.org>"
            )
            return "OK", [(b"", b"From: " + sender + b"\r\n\r\n")]

        self.t.client.uid.side_effect = mailbox
        self.t.ids = b"11"
        self.data["orders"] = [{"id": 784812, "billing": {"email": "ada@example.org"}}]
        state = self.enable("customers", agents=True)
        self.assertEqual(state["counts"]["customers"]["value"], 0)
        self.t.ids = b"11 12"
        self.advance()
        self.tick()
        state = watch.status(self.m)
        self.assertEqual(state["counts"]["customers"]["value"], 1)
        review = state["reviews"][0]
        self.assertEqual((review["agent"], review["source"]), ("sales", "customers"))
        self.assertEqual(review["command"], "Check customer emails")
        turn = self.case.ask(review["command"], channel="voice")
        self.assertIn("784812", turn["reply"])
        for private in ("example.org", "784812"):
            self.assertNotIn(private, str((self.m.app_watch(), state, turn["spoken_reply"])))
        self.assertTrue(all(m == "GET" and p.endswith("/orders") for m, _, p in self.case.calls))
        self.data["orders"] = [{"id": 784812}]
        self.advance()
        self.tick()
        self.assertEqual(watch.status(self.m)["failed"], ["customers"])
        spoken = self.case.ask("Show app alerts", channel="voice")["spoken_reply"]
        self.assertIn("couldn't check", spoken)
        self.assertIn("Last known update", spoken)

    def test_sales_matches_exact_items_and_keeps_identifiers_transient(self):
        self.enable("orders", "stock", agents=True)
        self.data["orders"] = [
            {"id": 784412, "line_items": [{"product_id": 21, "name": "Private Item"}]},
            {"id": 784413, "line_items": [{"product_id": 21, "variation_id": 42}]},
            {"id": 784414},
        ]
        self.advance()
        self.tick()
        state = watch.status(self.m)
        self.assertEqual(state["reviews"][0]["priority"], 0)
        self.assertIn("1 order matches", str(state["reviews"]))
        self.assertNotIn("784412", str(self.m.app_watch()))
        self.assertNotIn("Private Item", str(self.m.app_watch()))
        turn = self.case.ask("check fulfillment risks", channel="voice")
        self.assertIn("784412", turn["reply"])
        self.assertNotIn("784413", turn["reply"])
        self.assertNotIn("784412", turn["spoken_reply"])
        self.assertIn("insufficient", turn["spoken_reply"])
        self.data["products"] = {}
        self.advance()
        self.tick()
        self.assertNotIn("_lines", str(self.m.app_watch()))
        self.assertNotIn("784412", str(self.m.app_watch()))
        self.assertNotIn("order matches", str(watch.status(self.m)["reviews"]))

    def test_bot_route_is_local_and_cannot_cross_scopes(self):
        from zeno import agent_bots, agent_runtime

        root = self.t.path.parent
        self.enable("mail", "orders", agents=True)
        self.t.ids = b"11 12 13"
        self.data["orders"].append({"id": 18})
        self.advance()
        self.tick()
        bot = agent_bots.deploy_bot("sales", "Review queue", "Review app alerts", data_dir=root)
        with patch.object(
            agent_runtime, "run_agent_with_tools", side_effect=AssertionError("model call")
        ) as cloud:
            report = agent_bots.run_bot(bot["id"], brain=self.case.brain, data_dir=root)
            self.assertTrue(report["ok"], report)
            self.assertIn("Processing orders", report["bot"]["last_output"])
            self.assertNotIn("Gmail", report["bot"]["last_output"])
            self.assertEqual(report["bot"]["tools_used"], ["local_app_review"])
            for role in ("builder", "trader", "nonexistent"):
                with self.assertRaises(ValueError):
                    agent_runtime.local_app_report(role, self.case.brain, root)
            with self.assertRaises(ValueError):
                agent_runtime.local_app_report("sales", self.case.brain, root.parent)
            watch.update(self.m, "pause")
            self.assertFalse(agent_bots.run_bot(bot["id"], brain=self.case.brain, data_dir=root)["ok"])
            cloud.assert_not_called()

    def test_monitoring_does_not_enable_agents_by_default(self):
        self.enable("mail")
        self.t.ids = b"12 13 99"
        self.advance()
        self.tick()
        self.assertTrue(watch.status(self.m)["pending"])
        self.assertFalse(watch.status(self.m)["reviews"])
        self.assertEqual(self.case.ask("show agent reviews")["status"], "clarify")

    def test_api_and_voice(self):
        server = dashboard.serve_async(self.case.brain, port=0)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        root = "http://127.0.0.1:" + str(server.server_port)
        token = re.search('name="zeno-token" content="([^"]+)"', requests.get(root, timeout=5).text)[1]
        h = {"X-Zeno-Token": token}
        endpoint = root + "/api/app-watch"
        self.assertEqual(requests.get(endpoint, timeout=5).status_code, 401)
        self.assertNotEqual(
            requests.post(endpoint, json={"action": "pause"}, timeout=5).status_code, 200
        )

        def send(**kw):
            return requests.post(endpoint, headers=h, json=kw, timeout=5)

        self.assertEqual(send(action="enable", sources=["made_up"], revision=0).status_code, 409)
        state = send(action="enable", sources=["mail"], revision=0).json()
        self.assertTrue(state["enabled"])
        self.t.ids = b"11 12 13 14"
        turn = self.case.ask("Check my monitored apps", channel="voice")
        self.assertIn("2 to 4", turn["reply"])
        self.assertEqual(turn["spoken_reply"], "Your unread email count went from 2 to 4.")
        self.assertTrue(turn["private_result"])
        self.assertNotIn("grants", json.dumps(requests.get(endpoint, headers=h, timeout=5).json()))
        self.case.ask("pause app monitoring", channel="voice")
        self.assertFalse(watch.status(self.m)["enabled"])
        self.assertEqual(self.case.ask("start app monitoring")["status"], "clarify")
