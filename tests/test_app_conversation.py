"""Exercise the shipped commands with real parsers and fake HTTP/device transports."""

import json
import re
import sys
import unittest
from unittest.mock import patch, MagicMock
from urllib.parse import urlsplit

import requests

from tests import test_operator_foundation as fixtures
from zeno import app_conversation as apps, config, dashboard, ears, service_setup, google_workspace


class AppTests(unittest.TestCase):
    def setUp(self):
        self.fixture = f = fixtures.Foundation("test_dashboard_real_entry")
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.brain = f.brain
        self.ask = f.ask
        self.enterContext(patch.object(service_setup, "_results", {}))
        self.tuya = MagicMock()
        self.tuya.__spec__ = MagicMock()
        self.tuya.Device.return_value.status.return_value = {"dps": {"1": True}}
        # Restoring the entire module table discards unrelated lazy imports.
        # A later import can then bypass patches on the original module.
        if "tinytuya" in sys.modules:
            self.addCleanup(sys.modules.__setitem__, "tinytuya", sys.modules["tinytuya"])
        else:
            self.addCleanup(sys.modules.pop, "tinytuya", None)
        sys.modules["tinytuya"] = self.tuya
        self.enterContext(patch("zeno.phone.adb_path", return_value="adb"))
        self.adb = self.enterContext(patch("zeno.phone._adb", side_effect=self.android))
        settings = {
            "store": dict(site_url="https://example.test", consumer_key="test", consumer_secret="fake"),
            "smarthome": dict(
                base_url="https://home.test",
                token="test",
                tuya_devices=[dict(id="lamp", name="Desk", ip="127.0.0.1", key="fake")],
            ),
            "broker": dict(api_key_id="test", api_secret_key="example", paper=True),
            "discord": dict(token="test"),
            "spotify": dict(access_token="example"),
        }
        (config.CONFIG_DIR / "config.json").write_text(json.dumps(settings), encoding="utf8")
        self.enterContext(patch("zeno.meta_api.resolve_key", return_value="fake"))
        self.enterContext(patch("zeno.meta_api._ig_user_id", return_value="12345"))
        self.calls = []
        self.fail_http = False
        self.followers = 24
        original = requests.Session.send

        def send(session, request, **kw):
            url = urlsplit(request.url)
            if url.hostname == "127.0.0.1":
                return original(session, request, **kw)
            self.calls.append((request.method, url.hostname, url.path))
            if self.fail_http:
                raise requests.Timeout("private-provider-error")
            response = requests.Response()
            response.status_code = 200
            response._content = json.dumps(self.response(url)).encode()
            return response

        self.enterContext(patch.object(requests.Session, "send", send))

    @staticmethod
    def android(args, **kwargs):
        if args == ["devices"]:
            return 0, "List of devices attached\nfixture\tdevice\n"
        return 0, "14" if args[-1].endswith("release") else "Example Phone"

    def response(self, url):
        p = url.path
        if url.hostname == "graph.facebook.com" and p.endswith("/me"):
            return dict(id="777",instagram_business_account=dict(id="12345"))
        if p.endswith("/conversations"):
            return dict(data=[dict(id="t1",participants={"data":[{"username":"Private sender"}]})])
        if p.endswith("/comments"):
            return dict(data=[dict(text="Private comment",timestamp="2027-03-12")])
        if p.endswith("/12345"):
            return dict(id="12345", username="fixture", followers_count=self.followers, media_count=4)
        if p.endswith("/media"):
            return dict(data=[dict(id="1", caption="Private caption", media_type="IMAGE")])
        if p.endswith("/@me"):
            return dict(bot=True)
        if p.endswith("/guilds"):
            return [dict(name="Private server")]
        if p.endswith("/search"):
            return dict(tracks=dict(items=[dict(name="Example", artists=[dict(name="Artist")])]))
        if p.endswith("/devices"):
            return dict(devices=[dict(name="Desk", is_active=True)])
        if p.endswith("/states"):
            return [dict(entity_id="light.lamp", attributes=dict(friendly_name="Desk"), state="on")]
        if p.endswith("/positions"):
            return [dict(symbol="TEST", qty=2)]
        if p.endswith("/account"):
            return dict(id="private", equity="125", cash="25")
        if p.endswith("/products"):
            return [dict(id=1, name="Tea")]
        if p.endswith("/orders"):
            return [dict(id=17, total="120", status="processing", billing={"email":"customer@example.org"})]
        if p.endswith("/orders/17"):
            return dict(id=17, total="120", status="processing")
        if p.endswith("/events"):
            return dict(items=[dict(summary="Private meeting", start={"date": "2030-01-01"})])
        if p.endswith("/files"):
            return dict(files=[dict(name="Private file")])
        if p.endswith("/tasks"):
            return dict(items=[dict(title="Private task")])
        raise AssertionError(p)

    def test_catalog_dashboard_and_voice(self):
        server = dashboard.serve_async(self.brain, port=0)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = "http://127.0.0.1:" + str(server.server_port)
        token = re.search('name="zeno-token" content="([^"]+)"', requests.get(url, timeout=5).text)[1]
        headers = {"X-Zeno-Token": token}
        services = requests.get(url + "/api/services/status", headers=headers, timeout=5).json()
        self.assertEqual(set(services), set(apps.NAMES))
        with patch.object(ears, "mic_enabled", return_value=True), patch.object(
            ears, "_speak_reply"
        ) as speak, patch.object(ears, "_stream_state", dict(ears._stream_state)):
            for key, info in services.items():
                self.fixture.workspace.return_value = "fixture" if key == "workspace" else ""
                self.assertTrue(info["examples"])
                for phrase in info["examples"]:
                    with self.subTest(phrase=phrase):
                        self.brain.voice_on = False
                        turn = requests.post(
                            url + "/api/chat", json={"text": phrase}, headers=headers, timeout=5
                        ).json()
                        self.assertEqual(turn["status"], "done", turn)
                        self.assertTrue(turn["private_result"])
                        self.assertIn(turn["trace"]["operation"].split(".")[0], (key, "mail"))
                        self.brain.voice_on = True
                        speak.reset_mock()
                        ears._handle_utterance(self.brain, "Hey Zeno, " + phrase)
                        speak.assert_called_once()
                        self.assertNotIn("Private", speak.call_args.args[1])
                        self.assertNotIn("went wrong", speak.call_args.args[1])
                        if key != "gmail":
                            self.assertEqual(turn["spoken_reply"], speak.call_args.args[1])
        self.assertFalse(self.fixture.memory.recent_turns())
        self.fixture.model.assert_not_called()
        self.assertEqual({method for method, _, _ in self.calls}, {"GET"})
        self.assertTrue(
            all(
                host == "paper-api.alpaca.markets"
                for _, host, path in self.calls
                if path in ("/v2/positions", "/v2/account")
            )
        )

    def test_failure_is_private_and_never_empty_success(self):
        self.fail_http = True
        self.adb.side_effect = OSError("private-provider-error")
        self.fixture.workspace.return_value = "fixture"
        self.tuya.Device.return_value.status.return_value = {}
        for entry in apps.READS:
            with self.subTest(op=entry.key):
                turn = self.ask(entry.example, channel="voice")
                self.assertEqual(turn["status"], "failed")
                self.assertNotIn("private-provider-error", str(turn))
                self.assertEqual(turn["trace"]["operation"], entry.key)
        self.fixture.model.assert_not_called()
        self.assertFalse(self.fixture.memory.recent_turns())

    def test_connected_briefing_voice_repeat_change_and_failure(self):
        self.fixture.workspace.return_value = "fixture"
        turn = self.ask("Hey Zeno, give me my daily briefing", channel="voice")
        self.assertEqual(turn["status"], "done", turn["reply"])
        self.assertIn("5 of 5", turn["reply"])
        self.assertIn("2 unread messages", turn["spoken_reply"])
        self.assertNotIn("Private meeting", str(turn))
        self.assertNotIn("Private task", str(turn))
        self.assertEqual(len(self.calls), 4)
        self.assertEqual(self.ask("say that again")["reply"], turn["spoken_reply"])
        self.assertEqual(len(self.calls), 4)
        self.followers += 1
        self.assertIn("Changed · Instagram", self.ask("what changed?")["reply"])
        self.fail_http = True
        self.assertEqual(self.ask("check again")["status"], "partial")
        self.fixture.client.uid.side_effect = OSError("sensitive")
        turn = self.ask("check again")
        self.assertEqual(turn["status"], "failed")
        self.assertNotIn("sensitive", str(turn))
        self.assertNotIn("private-provider-error", str(turn))
        self.assertFalse(self.fixture.memory.recent_turns())
        self.fixture.model.assert_not_called()

    def test_briefing_skips_missing_and_returns_on_timeout(self):
        from threading import Event
        from zeno import app_briefing

        with patch.object(app_briefing, "_plan", return_value={}):
            self.assertEqual(self.ask("daily briefing")["status"], "clarify")
        gate = Event()
        try:
            with patch.object(
                app_briefing, "_plan", return_value={"Slow": lambda: gate.wait(4)}
            ), patch.object(app_briefing, "DEADLINE", 0.01):
                turn = self.ask("daily briefing")
                self.assertEqual(turn["status"], "failed")
                self.assertIn("Timed out", turn["reply"])
        finally:
            gate.set()
        self.fixture.model.assert_not_called()

    def test_order_customer_exact_matching_and_private_followup(self):
        order = {"id": 17, "billing": {"email": "ada@example.org"}}

        def lookup(command, *args):
            if command == "search":
                self.assertEqual(args[-1], '"ada@example.org"')
                return "OK", [b"11 12"]
            name = (
                b"Ada <ada@example.org>"
                if args[0] == b"11"
                else b'"ada@example.org" <notada@example.org>'
            )
            return "OK", [
                (b"", b"From: " + name + b"\r\nSubject: Ticket " + args[0] + b"\r\n\r\nDetails")
            ]

        self.fixture.client.uid.side_effect = lookup
        with patch("zeno.ecommerce.woo_request", return_value=order):
            t = self.ask("Find emails for order 17", channel="voice")
            self.assertEqual(t["trace"]["operation"], "mail.customer")
            self.assertIn("Ticket 11", t["reply"])
            self.assertNotIn("Ticket 12", t["reply"])
            self.assertNotIn("example.org", t["spoken_reply"])
            self.assertIn("Details", self.ask("Read the first one")["reply"])
            order["billing"]["email"] = "new@example.org"
            self.assertEqual(self.ask("check again")["status"], "failed")
        self.assertFalse(self.fixture.memory.recent_turns())
        self.fixture.model.assert_not_called()

    def test_order_customer_no_guesses_or_unknown_mailbox(self):
        with patch("zeno.ecommerce.woo_request", return_value={"id": 99}) as store:
            self.fixture.workspace.return_value = "fixture"
            self.assertEqual(self.ask("Find emails for order 17")["status"], "clarify")
            store.assert_not_called()
            self.assertEqual(self.ask("Find IMAP emails for order 17")["status"], "failed")
            store.assert_called_once_with("orders/17")
            self.fixture.client.uid.assert_not_called()
        self.fixture.model.assert_not_called()

    def test_voice_read_homophones_leave_writes_and_names_alone(self):
        self.assertEqual(
            self.ask("Check to your devices.", channel="voice")["trace"]["operation"], "tuya.states"
        )
        self.ask("Show on Red Male.", channel="voice")
        self.assertIn(
            ("search", None, "UNSEEN"), [c.args for c in self.fixture.client.uid.call_args_list]
        )
        with patch("zeno.spotify.search_tracks", return_value={"ok": True, "tracks": []}) as search:
            self.ask("Search Spotify for Jaz.", channel="voice")
            search.assert_called_with("jazz", limit=5)
            self.ask("Search Spotify for Jaz.")
            search.assert_called_with("Jaz", limit=5)
        for phrase in (
            "Turn off to your devices",
            "Read emails from Jaz",
            "Draft email to Jaz",
            "Search Spotify for Jaz Smith",
        ):
            self.assertEqual(apps.spoken_read(phrase), phrase)
        self.fixture.model.assert_not_called()

    def test_scope_and_followups(self):
        self.assertIn("24 followers", self.ask("How many Instagram followers do I have?")["reply"])
        self.assertIn("24 followers", self.ask("say that again")["reply"])
        self.assertEqual(len(self.calls), 1)
        self.assertIsNone(self.brain.app_conversation.handle("check again", 77))
        self.assertIn("No change", self.ask("check again")["reply"])
        self.followers = 28
        self.assertIn("changed", self.ask("what changed")["reply"])
        self.assertIn("#17", self.ask("can you check my order number 17?")["reply"])
        self.assertIn("Private server", self.ask("list discord servers")["reply"])
        self.ask("check inbox")
        self.assertIn("messages", self.ask("check again")["reply"])
        self.assertIn("Instagram", self.ask("What can you do with Instagram?")["reply"])
        self.assertIn("WooCommerce", self.ask("what apps are connected?")["reply"])
        self.fixture.model.assert_not_called()

    def test_missing_permissions_currency_and_count_boundaries(self):
        self.assertIn("unavailable", self.ask("check Instagram engagement")["reply"])
        threads = self.ask("check my Instagram DMs")
        self.assertEqual(threads["status"], "done")
        self.assertIn("Private sender",threads["reply"])
        self.assertNotIn("Private sender",threads["spoken_reply"])
        self.assertIn("accepted", self.ask("is Discord connected?")["reply"])
        self.assertEqual(self.ask("check my inbox for new emails")["status"], "done")
        rows = [
            dict(status="processing", id=i, total=amount, currency=code)
            for i, (amount, code) in enumerate(
                [("1.10", "USD"), ("2.20", "USD"), ("5", "INR"), ("NaN", "USD"), ("4", None)], 1
            )
        ]
        with patch("zeno.ecommerce.woo_request", return_value=rows):
            answer = self.ask("Which orders need shipping?")["reply"]
            self.assertIn("USD 3.30", answer)
            self.assertIn("INR 5", answer)
            self.assertIn("2 missing", answer)
        self.fixture.model.assert_not_called()

    def test_scope_probe_and_secret_roundtrip(self):
        self.fixture.workspace.side_effect = lambda: config._read_json(
            config.CONFIG_DIR / google_workspace._TOKEN_FILE
        ).get("token", "")
        value = "private_google_token_fixture"
        state = service_setup.save_setup("workspace", {"token": value})
        self.assertEqual(state["state"], "Unverified")
        self.assertNotIn(value, str(service_setup.setup_fields("workspace")))
        with patch.object(
            google_workspace,
            "_request",
            side_effect=[
                {"kind": "calendar#events"},
                ValueError("denied"),
                {"kind": "tasks"},
                ValueError("denied"),
            ],
        ):
            state = service_setup.probe("workspace")
        self.assertEqual(state["state"], "Connected")
        self.assertIn("Unverified drive, gmail", state["detail"])
        self.assertFalse(service_setup.clear_setup("workspace")["configured"])

    def test_queries_do_not_capture_unrelated_work_or_mutations(self):
        for line in (
            "orders",
            "calendar",
            "open instagram",
            "post to instagram",
            "send a discord message",
            "delete my orders",
            "buy aapl",
            "turn off the lights",
            "play rock on spotify",
            "explain my calendar code",
            "check order 17 and refund it",
        ):
            self.assertIsNone(apps.match_read(line), line)
        with patch("zeno.broker._cfg", return_value={"paper": False, "key": "a", "secret": "b"}):
            self.assertEqual(self.ask("show alpaca positions")["status"], "failed")
        self.assertFalse(self.calls)

    def test_draft_is_reviewed_bound_and_never_sent(self):
        text = "Draft email to owner@example.org | Invoice | Thank you!"
        self.assertEqual(self.ask(text)["status"], "failed")
        self.fixture.workspace.return_value = "fake-private-token"
        with patch.object(google_workspace, "_request", return_value={"id": "abc"}) as api:
            pending = self.ask(text)
            api.assert_not_called()
            self.assertEqual(self.ask(text, channel="voice")["approval_id"], pending["approval_id"])
            self.assertFalse(self.fixture.memory.update_approval_payload(pending["approval_id"], "{}"))
            self.assertIn("Thank you!", self.fixture.memory.pending_approvals()[0]["detail"])
            self.assertEqual(self.brain._decide_action(pending["approval_id"], True).status, "done")
            api.assert_called_once()
            self.assertTrue(api.call_args.args[1].endswith("/drafts"))
            pending = self.ask(
                "Draft email to owner@example.org subject Hello message See you.", channel="voice"
            )
            self.fixture.workspace.return_value = "changed"
            self.assertEqual(self.brain._decide_action(pending["approval_id"], True).status, "failed")
            api.assert_called_once()
        self.assertFalse(self.fixture.memory.recent_turns())
        self.fixture.model.assert_not_called()

    def test_dashboard_draft_access_change_and_ambiguous_receipt(self):
        draft = dict(to="owner@example.org", subject="Hello", message="A private draft")
        def queue():
            return self.brain._request_approval("google_workspace_draft", "Review draft", draft).approval_id
        self.fixture.workspace.return_value = "old-account"
        with patch.object(google_workspace, "_request") as api:
            aid = queue()
            self.fixture.workspace.return_value = "other-account"
            self.assertEqual(self.brain._decide_action(aid, True).status, "failed")
            api.assert_not_called()
            for missing in ({"id": "  "}, requests.Timeout("private-provider-error"), None):
                api.side_effect = [missing]
                aid = queue()
                reply = self.brain._decide_action(aid, True)
                self.assertEqual(reply.status, "partial")
                self.assertNotIn("private-provider-error", str(reply))
                self.assertEqual(self.brain._decide_action(aid, True).status, "failed")
            self.assertEqual(api.call_count, 3)

    def test_missing_publication_id_never_reports_success(self):
        pending = self.ask("instagram post https://example.test/image.jpg | Hello")
        with patch("zeno.meta_api.publish_media", return_value={"id": ""}):
            self.assertEqual(self.brain._decide_action(pending["approval_id"], True).status, "partial")

    def test_approval_binding_and_single_execution(self):
        def states(state):
            return {"ok": True, "entities": [dict(entity_id="light.lamp", name="Desk", state=state)]}

        with patch(
            "zeno.smarthome.list_entities", side_effect=[states("on"), states("on"), states("off")]
        ), patch("zeno.smarthome.call_service", return_value={"ok": True}) as write:
            turn = self.ask("Hey Zeno, turn off the Desk in Home Assistant", channel="voice")
            self.assertEqual(turn["status"], "waiting_approval")
            aid = turn["approval_id"]
            self.assertTrue(aid)
            self.assertEqual(self.ask("approve " + str(aid), channel="voice")["status"], "failed")
            write.assert_not_called()
            self.assertEqual(self.brain._decide_action(aid, True).status, "done")
            self.assertEqual(self.brain._decide_action(aid, True).status, "failed")
            write.assert_called_once()
        turn = self.ask("turn on Desk with tuya")
        self.assertEqual(turn["status"], "waiting_approval")
        self.brain._decide_action(turn["approval_id"], False)
        self.tuya.Device.return_value.set_status.assert_not_called()

    def test_order_changed_before_approval_and_uncertain_write(self):
        order = dict(id=17, status="processing", total="120")
        for later, receipt, expected in (
            (dict(order, total="125"), None, "failed"),
            (order, dict(id=17, status="completed"), "done"),
            (order, dict(id=21, status="completed"), "partial"),
            (order, requests.Timeout("private-provider-error"), "partial"),
        ):
            with patch("zeno.ecommerce.woo_request", side_effect=[order, later, receipt]) as call:
                turn = self.ask("Mark WooCommerce order 17 as completed")
                self.assertEqual(turn["status"], "waiting_approval")
                self.assertEqual(call.call_count, 1)
                decision = self.brain._decide_action(turn["approval_id"], True)
                self.assertEqual(decision.status, expected)
                self.assertNotIn("private-provider-error", decision)
                self.assertEqual(call.call_count, 2 if expected == "failed" else 3)
                if expected != "failed":
                    self.assertEqual(call.call_args.kwargs["method"], "PUT")

    def test_ambiguous_or_expired_device(self):
        duplicate = dict(entity_id="light.desk", name="Lamp", state="on")
        with patch(
            "zeno.smarthome.list_entities", return_value=dict(ok=True, entities=[duplicate, duplicate])
        ):
            self.assertEqual(self.ask("Turn off Lamp with Home Assistant")["status"], "clarify")
            self.assertEqual(self.fixture.memory.pending_approvals(), [])
        turn = self.ask("Turn off Desk with Home Assistant")
        with patch("zeno.app_changes.time") as clock, patch("zeno.smarthome.call_service") as write:
            clock.time.return_value = 10**12
            self.assertEqual(self.brain._decide_action(turn["approval_id"], True).status, "failed")
            write.assert_not_called()
        self.fixture.model.assert_not_called()
