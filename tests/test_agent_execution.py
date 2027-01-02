"""Real local databases and approval dispatcher, no model or connected-account writes."""

from concurrent.futures import ThreadPoolExecutor
import unittest
from unittest.mock import patch

from tests import test_app_watch as fixtures
from zeno import agent_bots, agent_runtime, agent_assignments as jobs, app_watch
from zeno.memory import Memory


class ExecutionTests(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.AppWatchTests("test_api_and_voice")
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.brain = self.f.case.brain
        self.m = self.f.m
        self.root = self.m.db_path.parent
        self.router = self.enterContext(
            patch.object(agent_runtime.router, "call_brain", side_effect=AssertionError("no model"))
        )

    def worker(self, role="sales", mission="Create a CRM opportunity"):
        return agent_bots.deploy_bot(role, "Test worker", mission, data_dir=self.root)["id"]

    def run_worker(self, bid):
        return agent_bots.run_bot(bid, brain=self.brain, data_dir=self.root)["bot"]

    def proposal(self, amount=100):
        self.router.side_effect = None
        self.router.return_value = {
            "tool_calls": [{"name": "crm_add_deal", "arguments": {"name": "Example", "value": amount}}]
        }
        bid = self.worker()
        pending = self.run_worker(bid)
        self.assertEqual(pending["status"], "waiting_approval", pending)
        self.assertEqual(self.run_worker(bid)["approval_id"], pending["approval_id"])
        self.router.assert_called_once()
        self.assertFalse(self.brain.suite.deal_list())
        return bid, pending["approval_id"]

    def test_crm_executes_once_and_worker_receives_the_result(self):
        bid, aid = self.proposal()
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(self.brain.handle, [f"approve {aid}"] * 2))
        self.assertCountEqual([r.status for r in results], ["done", "failed"])
        self.assertEqual(len(self.brain.suite.deal_list()), 1)
        bot = agent_bots.list_bots(data_dir=self.root)[0]
        self.assertEqual(bot["status"], "done")
        self.assertIn("Deal #", bot["last_output"])

    def test_three_sales_workers_share_exact_deal_and_receipt(self):
        first, aid = self.proposal()
        for _ in range(2):
            self.assertEqual(self.run_worker(self.worker())["approval_id"], aid)
        self.assertEqual(len(self.m.pending_approvals()), 1)
        self.assertIn(first, self.m.get_approval(aid)["payload"])
        self.assertEqual(self.decide(aid).status, "done")
        self.assertEqual(len(self.brain.suite.deal_list()), 1)
        completed = [bot for bot in agent_bots.list_bots(data_dir=self.root) if bot.get("approval_id") == aid]
        self.assertEqual(len(completed), 3)
        self.assertTrue(all(b["status"] == "done" and "Deal #" in b["last_output"] for b in completed))
        # An intentional new request after completion gets its own review.
        self.assertNotEqual(self.run_worker(first)["approval_id"], aid)

    def test_direct_delegation_executes_after_review_and_stays_local(self):
        from zeno import workstation

        self.enterContext(patch.object(workstation, "REMINDERS_FILE", self.root / "reminders.json"))
        from zeno.workstation import add_reminder
        self.assertEqual(add_reminder.__globals__["REMINDERS_FILE"], self.root / "reminders.json")
        for phrase in (
            "Ask Sales to add a deal called Northwind for 250",
            "Ask School to create a flashcard Capital of Spain answer Madrid",
            "Ask Critic to log a decision Restock because stock is low",
            "Ask Operator to remind me in 15 minutes to call the supplier",
            "Ask Researcher to save a note Study saying Trial had two groups",
        ):
            turn = self.f.case.ask(phrase, channel="voice")
            self.assertEqual(turn["status"], "waiting_approval", turn)
            aid = turn["approval_id"]
            self.assertEqual(self.f.case.ask(phrase)["approval_id"], aid)
            self.assertFalse(self.m.update_approval_payload(aid, "{}"))
            self.assertEqual(self.decide(aid).status, "done")
            self.assertEqual(self.decide(aid).status, "failed")
        self.assertEqual(self.brain.suite.deal_list()[0]["name"], "Northwind")
        self.assertEqual(self.brain.suite.card_due()[0]["answer"], "Madrid")
        self.assertEqual(self.brain.suite.decision_list()[0]["title"], "Restock")
        self.assertTrue((self.root / "reminders.json").is_file())
        self.assertEqual([r["text"] for r in workstation.list_reminders()], ["call the supplier"])
        self.assertEqual(self.brain.second_brain.list_entries(domain="research")[0]["title"], "Study")
        self.assertFalse(self.m.pending_approvals())
        self.assertFalse(self.m.recent_turns())
        self.assertEqual(len(self.m.assignment_history()), 5)
        self.assertNotIn("Madrid", str(self.m.assignment_history()))
        self.router.assert_not_called()

    def test_specialist_scope_blocks_direct_request(self):
        response = self.f.case.ask("Ask Trader to add a deal called Northwind for 100")
        self.assertEqual(response["status"], "failed")
        self.assertFalse(self.m.pending_approvals())

    def test_denied_worker(self):
        bid, aid = self.proposal()
        self.assertEqual(self.brain.handle(f"deny {aid}").status, "denied")
        self.assertEqual(agent_bots.list_bots(data_dir=self.root)[0]["status"], "denied")
        self.assertFalse(self.brain.suite.deal_list())

    def test_paused_worker_cannot_execute(self):
        bid, aid = self.proposal()
        agent_bots.toggle_bot(bid, False, data_dir=self.root)
        self.assertEqual(self.brain.handle(f"approve {aid}").status, "failed")
        self.assertFalse(self.brain.suite.deal_list())

    def test_crm_rejection_is_not_a_success(self):
        bid, aid = self.proposal(-3)
        self.assertEqual(self.brain.handle(f"approve {aid}").status, "failed")
        self.assertEqual(agent_bots.list_bots(data_dir=self.root)[0]["status"], "failed")
        self.assertFalse(self.brain.suite.deal_list())

    def mail_update(self):
        self.f.enable("mail", agents=True)
        self.f.t.ids = b"11 12 13"
        self.f.advance()
        self.f.tick()

    def decide(self, aid, choice="approve"):
        return self.brain.handle(f"{choice} {aid}")

    def test_voice_bot_and_dashboard_share_one_task_across_restart(self):
        self.mail_update()
        voice = self.f.case.ask("Ask operator to create a task", channel="voice")
        self.assertEqual(voice["status"], "waiting_approval", voice)
        aid = voice["approval_id"]
        bid = self.worker("operator", "Create Inbox task")
        self.assertEqual(self.run_worker(bid)["approval_id"], aid)
        self.assertEqual(len(self.m.pending_approvals()), 1)
        self.assertFalse(self.m.assignment(aid)["artifact"])
        self.assertEqual(self.f.case.ask("approve " + str(aid), channel="voice")["status"], "failed")
        self.assertEqual(self.decide(aid).status, "done")
        self.assertEqual(agent_bots.list_bots(data_dir=self.root)[0]["status"], "done")
        reopened = Memory(self.m.db_path)
        self.addCleanup(reopened.close)
        self.assertIn("Review unread", reopened.assignment(aid)["artifact"])
        self.assertEqual(jobs.propose(reopened, "operator", "task").approval_id, aid)
        self.assertFalse(self.m.pending_approvals())
        self.assertIn("Inbox task", self.f.case.ask("Show agent tasks")["reply"])
        self.assertTrue(reopened.close_assignment(aid))
        self.assertFalse(self.m.close_assignment(aid))
        self.router.assert_not_called()

    def test_changed_disabled_denied_and_edited(self):
        from zeno import agents

        self.mail_update()
        with self.assertRaises(app_watch.WatchError):
            jobs.propose(self.m, "operator", "hold")

        def queue():
            return jobs.propose(self.m, "operator", "task").approval_id

        aid = queue()
        self.assertEqual(self.decide(aid, "deny").status, "denied")
        aid = queue()
        self.m.update_approval_payload(aid, "{}")
        self.assertEqual(self.decide(aid).status, "failed")
        aid = queue()
        agents.set_agent_enabled("operator", False, data_dir=self.root)
        self.assertEqual(self.decide(aid).status, "failed")
        agents.set_agent_enabled("operator", True, data_dir=self.root)
        aid = queue()
        self.f.t.ids = b"11"
        self.f.advance()
        self.f.tick()
        self.assertEqual(self.decide(aid).status, "failed")
        aid = queue()
        app_watch.update(self.m, "pause")
        self.assertEqual(self.decide(aid).status, "failed")
        self.assertFalse(any(r["artifact"] for r in self.m.assignment_history()))

    def test_parallel_proposals_share_one_target_lookup(self):
        self.mail_update()
        with patch.object(jobs, "_prepare", wraps=jobs._prepare) as prepare, ThreadPoolExecutor(3) as pool:
            proposals = list(pool.map(lambda _: jobs.propose(self.m, "operator", "google"), range(3)))
        prepare.assert_called_once()
        self.assertEqual(len({p.approval_id for p in proposals}), 1)
        self.assertEqual(len(self.m.pending_approvals()), 1)
        self.assertEqual({p.status for p in proposals}, {"waiting_approval"})

    def test_google_task_receipt_and_changed_token(self):
        self.mail_update()
        aid = jobs.propose(self.m, "operator", "google").approval_id
        self.f.t.workspace.return_value = "new-account"
        self.assertEqual(self.decide(aid).status, "failed")
        self.assertFalse(self.f.case.calls)
        aid = jobs.propose(self.m, "operator", "google").approval_id
        self.f.data["tasks"] = {"id": "abc", "title": "Review unread messages"}
        self.assertEqual(self.decide(aid).status, "done")
        self.assertEqual(self.decide(aid).status, "failed")
        self.assertEqual(
            self.f.case.calls, [("POST", "tasks.googleapis.com", "/tasks/v1/lists/@default/tasks")]
        )

    def test_opt_in_scheduler_prepares_only_once_and_retires_old_requests(self):
        self.f.enable("mail", agents=True, prepare=True)
        self.assertFalse(self.m.pending_approvals())

        def cycle(ids):
            self.f.t.ids = ids
            self.f.advance()
            self.f.tick()
            return self.m.pending_approvals()

        aid = cycle(b"11")[0]["id"]
        self.assertEqual([r["id"] for r in cycle(b"11")], [aid])
        self.assertIsNone(self.m.assignment(aid)["artifact"])
        self.assertEqual(self.decide(aid, "deny").status, "denied")
        self.assertFalse(cycle(b"11"))
        second = cycle(b"11 12 13")[0]["id"]
        third = cycle(b"11 12 13 14")[0]["id"]
        self.assertEqual(self.m.get_approval(second)["status"], "superseded")
        self.assertEqual(self.decide(second).status, "failed")
        self.assertEqual(self.decide(third).status, "done")
        self.assertFalse(cycle(b"11 12 13 14"))
        self.assertEqual(len([r for r in self.m.assignment_history() if r["artifact"]]), 1)

    def test_expiry_and_new_review(self):
        self.mail_update()
        aid = jobs.propose(self.m, "operator", "google").approval_id
        with patch("zeno.memory.time.time", return_value=self.m.assignment(aid)["expires"] + 1):
            self.assertFalse(self.m.pending_approvals())
        self.assertEqual(self.m.get_approval(aid)["status"], "expired")
        self.assertEqual(self.decide(aid).status, "failed")
        self.assertNotEqual(jobs.propose(self.m, "operator", "google").approval_id, aid)

    def test_race_two_database_connections_one_proposal(self):
        self.mail_update()
        other = Memory(self.m.db_path)
        self.addCleanup(other.close)
        with ThreadPoolExecutor(2) as pool:
            receipts = list(
                pool.map(lambda memory: jobs.propose(memory, "operator", "task"), [self.m, other])
            )
        self.assertEqual(receipts[0].approval_id, receipts[1].approval_id)
        self.assertEqual(len(self.m.pending_approvals()), 1)

    def test_ambiguous_receipt_and_timeout_do_not_retry(self):
        self.mail_update()
        aid = jobs.propose(self.m, "operator", "google").approval_id
        self.f.case.fail_http = True
        self.assertEqual(self.decide(aid).status, "partial")
        self.assertEqual(jobs.propose(self.m, "operator", "google").approval_id, aid)
        self.assertFalse(self.m.pending_approvals())
        self.assertEqual(len(self.f.case.calls), 1)

    def test_marketer_and_guardian(self):
        self.f.enable("instagram", agents=True)
        self.f.data["media"]["data"][0]["comments_count"] = 8
        self.f.advance()
        self.f.tick()
        aid = jobs.propose(self.m, "marketer", "report").approval_id
        self.assertEqual(self.decide(aid).status, "done")
        self.assertIn("8 comments", self.m.assignment(aid)["artifact"])
        self.f.case.fail_http = True
        self.f.advance()
        self.f.tick()
        aid = jobs.propose(self.m, "guardian", "retry").approval_id
        self.f.case.fail_http = False
        self.assertEqual(self.decide(aid).status, "done")
        self.assertFalse(app_watch.status(self.m)["failed"])
        self.assertTrue(all(row[0] == "GET" for row in self.f.case.calls))

    def test_order_hold_only_when_match_is_still_current(self):
        self.f.enable("orders", "stock", agents=True)
        self.f.data["orders"] = [{"id": 120, "line_items": [{"product_id": 21}]}]
        self.f.data["120"] = {"id": 120, "status": "processing"}
        self.f.advance()
        self.f.tick()
        aid = jobs.propose(self.m, "sales", "hold").approval_id
        self.f.data["products"] = []
        self.assertEqual(self.decide(aid).status, "failed")
        self.assertTrue(all(row[0] == "GET" for row in self.f.case.calls))
        self.f.data["products"] = [{"id": 21}]
        aid = jobs.propose(self.m, "sales", "hold").approval_id
        previous = self.f.case.response
        self.f.case.response = lambda url: (
            {"id": 120, "status": "on-hold"} if self.f.case.calls[-1][0] == "PUT" else previous(url)
        )
        self.assertEqual(self.decide(aid).status, "done")
        self.assertEqual(sum(row[0] == "PUT" for row in self.f.case.calls), 1)

    def test_gmail_draft_no_send_and_no_leak(self):
        self.f.data["orders"] = [{"id": 31, "billing": {"email": "ada@example.org"}}]
        self.f.t.ids = b""
        self.f.enable("customers", agents=True)
        self.f.t.ids = b"23"
        self.f.t.client.uid.side_effect = lambda op, *args: (
            ("OK", [self.f.t.ids])
            if op == "search"
            else ("OK", [(b"", b"From: Ada <ada@example.org>\r\n\r\n")])
        )
        self.f.advance()
        self.f.tick()
        turn = self.f.case.ask("Sales create a Gmail draft", channel="voice")
        self.assertEqual(turn["status"], "waiting_approval", turn)
        self.assertNotIn("ada@", str(turn))
        self.f.data["drafts"] = {"id": "draft123"}
        self.assertEqual(self.decide(turn["approval_id"]).status, "done")
        writes = [p for method, host, p in self.f.case.calls if method != "GET"]
        self.assertEqual(writes, ["/gmail/v1/users/me/drafts"])
        self.assertNotIn("ada@", str(self.m.assignment_history()))
        self.assertFalse(self.m.recent_turns())
