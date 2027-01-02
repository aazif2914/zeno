"""Isolated PC requests with a scripted Android accessibility bridge."""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch, Mock

from tests.test_autopilot import _node, _FakeGateway
from tests import test_personal_assistant as fixtures
from zeno import navigation


def phone(screens):
    gw = _FakeGateway(screens)
    gw.tls = True
    gw.companion = SimpleNamespace(owner="one")
    gw.status = lambda: {"online":["one","two"]}
    gw.registry = Mock()
    gw.registry.get.return_value = {"tier":"dangerous"}
    return gw


class Navigation(TestCase):
    def setUp(self):
        self.c = fixtures.PersonalAssistant("test_interactive")
        self.c.setUp()
        self.addCleanup(self.c.doCleanups)
        self.b = self.c.case.brain
        self.home = [_node("Home"), _node("Network", clickable=True)]
        self.final = [_node("Network settings"), _node("Wi-Fi", clickable=True)]
        self.gw = self.b.connect_gateway = phone([self.home, self.home, self.final])
        self.line = "On my phone, open Network and verify Network settings"

    def test_voice_approval_and_receipt(self):
        request = self.c.ask(self.line, channel="voice")
        self.assertEqual(request["status"], "waiting_approval", request["reply"])
        self.assertTrue(request["private_result"])
        aid = request["approval_id"]
        self.assertEqual(aid, self.c.ask(self.line)["approval_id"])
        self.assertFalse(self.gw.calls)
        receipt = self.b._decide_action(aid, True)
        self.assertEqual(receipt.status, "done", receipt)
        self.assertIn("Verified 1/1", receipt)
        self.assertEqual("failed", self.b._decide_action(aid, True).status)
        self.assertEqual(sum(a=="ui_tap" for a,_ in self.gw.calls), 1)
        self.assertEqual(self.b.memory.desktop_receipts()[0]["status"], "done")
        history = self.c.ask("What did you verify?", channel="voice")
        self.assertTrue(history["private_result"])
        self.assertIn("Network settings", history["reply"])
        from zeno.memory import Memory
        reopened = Memory(self.c.m.db_path)
        self.addCleanup(reopened.close)
        self.assertIn("Network settings", navigation.history(reopened))
        self.assertFalse(reopened.claim_approval(aid))
        self.assertFalse(self.c.m.recent_turns())
        self.c.case.fixture.model.assert_not_called()

    def test_unverified_first_step_does_not_continue(self):
        self.gw.screens = [self.home, self.home, [_node("Display settings"), _node("Wi-Fi", clickable=True)]]
        ask = self.c.ask(self.line+", then open Wi-Fi and verify Wi-Fi details")
        with patch.object(navigation, "_wait", side_effect=ValueError("unverified")):
            self.assertEqual(self.b._decide_action(ask["approval_id"], True).status, "partial")
        self.assertEqual(sum(a=="ui_tap" for a,_ in self.gw.calls), 1)

    def test_wrong_owner_and_revocation(self):
        ask = self.c.ask(self.line)
        self.gw.companion.owner = "two"
        self.assertEqual(self.b._decide_action(ask["approval_id"], True).status, "failed")
        self.gw.registry.get.return_value = {"tier":"control"}
        self.assertEqual(self.c.ask(self.line)["status"], "clarify")
        self.assertFalse(self.gw.calls)

    def test_duplicate_and_changed_controls(self):
        for fresh in (self.home+self.home, [_node("Other")], self.home+self.final,
                      [_node("Home"),_node("Network", x=20, clickable=True)]):
            self.gw.dump_count = 0
            self.gw.screens = [self.home, fresh]
            ask = self.c.ask(self.line)
            self.assertEqual(self.b._decide_action(ask["approval_id"], True).status, "failed")
        self.assertFalse(any(a=="ui_tap" for a,_ in self.gw.calls))

    def test_browser_request(self):
        for channel in ("dashboard","voice"):
            turn = self.c.ask("On https://example.org, open Invoice 17 and verify Invoice 17 details", channel=channel)
            self.assertEqual(turn["status"], "waiting_approval", turn["reply"])
            self.assertEqual(self.b._decide_action(turn["approval_id"], False).status, "denied")
        self.c.case.fixture.model.assert_not_called()

    def test_invalid_requests(self):
        for line in ("On my phone, open Invoice 17 and verify Invoice 34",
                     "On my phone, tap Delete and verify Deleted",
                     "On https://example.org/?k=1, open Help and verify Help page",
                     "On my phone, open Settings"):
            self.assertEqual(self.c.ask(line)["status"], "clarify", line)
        self.assertFalse(self.c.m.pending_approvals())

    def test_step_success_is_not_goal_success(self):
        from zeno.web_tasks import parse_steps
        import json
        steps = parse_steps("goto https://example.org ; click #open ; verify Invoice 17")
        self.assertEqual(steps[-1], {"do":"verify","label":"Invoice 17"})
        for verified, status in ((False,"partial"),(True,"done")):
            row = dict(kind="web_action", payload=json.dumps({"steps":steps if verified else steps[:2]}))
            with patch("zeno.web_tasks.run_steps", return_value={"ok": True, "verified":verified}):
                self.assertEqual(self.b._dispatch_approval(row).status, status)

    def test_changed_screen_cannot_receive_a_second_tap(self):
        unrelated = [_node("Other screen"), _node("Wi-Fi", clickable=True)]
        self.gw.screens = [self.home,self.home,self.final,self.final,unrelated,unrelated,
                           [_node("Wi-Fi details")]]
        ask = self.c.ask(self.line + ", then open Wi-Fi and verify Wi-Fi details")
        receipt = self.b._decide_action(ask["approval_id"], True)
        self.assertEqual(receipt.status, "partial")
        self.assertEqual(sum(a=="ui_tap" for a,_ in self.gw.calls), 1)

    def test_only_visible_controls_with_known_visibility_can_receive_a_tap(self):
        for visible in (False,None):
            node = _node("Network", clickable=True)
            if visible is None:
                del node["visible"]
            else:
                node["visible"]=False
            self.gw.screens = [[node]]
            ask = self.c.ask(self.line)
            self.assertEqual(self.b._decide_action(ask["approval_id"], True).status, "failed")
        self.assertFalse(any(a=="ui_tap" for a,_ in self.gw.calls))

    def test_multistep_with_blocked_second_action(self):
        self.gw.screens = [self.home,self.home,self.final,self.final,
                           [_node("Network settings"), _node("Wi-Fi", clickable=False)]]
        ask = self.c.ask(self.line + ", then open Wi-Fi and verify Wi-Fi details")
        receipt = self.b._decide_action(ask["approval_id"], True)
        self.assertEqual(receipt.status, "partial")
        self.assertIn("Verified 1", receipt)
        self.assertEqual(sum(a=="ui_tap" for a,_ in self.gw.calls), 1)
