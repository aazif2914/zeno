import re
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import requests

from zeno import config, dashboard, dialogue, gmail, google_workspace
from zeno.brain import Brain
from zeno.conversation import run_turn
from zeno.memory import Memory
from zeno.speech_stream import EarlySpeech


class Foundation(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True)))
        self.enterContext(patch.object(config, "CONFIG_DIR", root))
        self.path = root / "test.db"
        self.memory = Memory(self.path)
        self.addCleanup(self.memory.close)
        self.brain = Brain(self.memory)
        self.brain.voice_on = False
        self.addCleanup(self.brain.second_brain.close)
        self.model = self.enterContext(
            patch("zeno.brain.call_brain", side_effect=AssertionError("Unexpected model"))
        )
        self.cfg = self.enterContext(
            patch.object(gmail, "_cfg", return_value=dict(user="u", password="p", host="example"))
        )
        self.workspace = self.enterContext(patch.object(google_workspace, "_token", return_value=""))
        self.client = self.enterContext(patch.object(gmail.imaplib, "IMAP4_SSL")).return_value
        self.client.select.return_value = ("OK", [b"2"])
        self.client.response.return_value = ("UIDVALIDITY", [b"1"])
        self.ids = b"11 12"
        self.client.uid.side_effect = self.uid

    def uid(self, command, *args):
        if command == "search":
            return "OK", [self.ids]
        self.assertEqual(command, "fetch")
        uid, query = args
        self.assertIn("BODY.PEEK", query)
        body = b"From: Ada\r\nSubject: Order " + uid + b"\r\n\r\nPrivate contents " + uid
        return "OK", [(b"", body)]

    def ask(self, text, **kwargs):
        return run_turn(self.brain, text, kwargs.pop("channel", "text"), **kwargs)

    def test_real_phrasings_without_model(self):
        for phrase in (
            "check my inbox",
            "read my unread emails",
            "check my Gmail",
            "mail inbox",
            "list emails",
            "show me my mail",
            "my inbox",
            "check inbox",
            "please check my email",
            "can you read my mail?",
            "what's in my inbox?",
            "check my Gmail inbox",
            "any new emails?",
            "show my latest emails",
            "show recent emails in my inbox",
            "read unread mail",
            "do I have any unread emails?",
            "check my mail again",
            "get my latest email",
            "read my emails from Ada",
        ):
            with self.subTest(phrase=phrase):
                reply = self.ask(phrase)
                self.assertIn("Order 12", reply["reply"])
                self.assertNotIn("Order 12", reply["spoken_reply"])
        self.client.select.assert_called_with("INBOX", readonly=True)
        self.assertIn(
            ("search", None, "ALL", "FROM", '"Ada"'), [c.args for c in self.client.uid.call_args_list]
        )
        self.assertEqual(self.memory.recent_turns(), [])

    def test_reference_survives_new_arrival(self):
        first = self.ask("Hey Zeno, check my inbox", channel="voice")
        self.assertEqual(first["trace"]["items"], 2)
        self.ids = b"12 13"
        message = self.ask("read the second one")
        self.assertIn("Private contents 11", message["reply"])
        self.assertNotIn("Private", message["spoken_reply"])
        self.assertIn("message 2", message["spoken_reply"])
        self.assertNotIn("on screen", message["spoken_reply"])
        self.assertIn("1 new", self.ask("anything new?")["reply"])
        self.assertIn("same messages", self.ask("check again")["reply"])
        self.ask("only unread")
        self.assertIn(("search", None, "UNSEEN"), [c.args for c in self.client.uid.call_args_list])
        self.assertEqual(self.memory.recent_turns(), [])
        self.assertFalse(self.memory.recall("Private contents"))

    def test_explicit_email_recovers_after_interruption(self):
        self.ask("check inbox")
        self.ids = b"12 13"
        self.ask("My name is Casey")
        reader = self.brain.mail_conversation
        self.assertIsNone(reader.handle("read the second one", 0))
        self.assertIn("Private contents 11", self.ask("read the second email", channel="voice")["reply"])
        reader.clear()
        self.assertEqual(self.ask("read the second email")["status"], "clarify")

    def test_no_wrong_account_or_stale_selection(self):
        self.ask("check my inbox")
        other = self.memory.create_thread()["id"]
        self.assertEqual(self.ask("read the second email", thread_id=other)["status"], "clarify")
        self.client.response.return_value = ("UIDVALIDITY", [b"2"])
        self.assertEqual(self.ask("read the first email", thread_id=0)["status"], "failed")
        self.ask("check inbox", thread_id=0)
        with patch("zeno.mail_conversation.time.monotonic", return_value=10**12):
            self.assertEqual(self.ask("read the first email", thread_id=0)["status"], "clarify")

    def test_empty_vs_error(self):
        self.ids = b""
        self.assertEqual(self.ask("check my inbox")["status"], "done")
        self.client.uid.side_effect = OSError("my secret")
        res = self.ask("check my inbox")
        self.assertEqual(res["status"], "failed")
        self.assertNotIn("my secret", str(res))
        self.assertNotIn("empty", res["reply"])

    def test_workspace_selection_and_permissions(self):
        self.workspace.return_value = "fixture"
        with patch.object(
            google_workspace,
            "_request",
            side_effect=[
                {"emailAddress": "owner"},
                {"messages": [{"id": "A"}]},
                {"payload": {"headers": [{"name": "Subject", "value": "Delivery"}]}},
                {"emailAddress": "owner"},
                {"id": "A", "labelIds": ["INBOX"], "snippet": "Arriving"},
                ValueError("token"),
            ],
        ) as api:
            self.assertEqual(self.ask("check my inbox")["status"], "clarify")
            api.assert_not_called()
            self.assertIn("Delivery", self.ask("check Workspace unread mail")["reply"])
            self.assertIn("UNREAD", api.call_args_list[1].kwargs["params"]["labelIds"])
            self.assertIn("Arriving", self.ask("read the first one")["reply"])
            self.assertEqual(self.ask("check Workspace inbox")["status"], "failed")
            self.assertTrue(all(c.args[0] == "GET" for c in api.call_args_list))

    def test_no_broad_mail_capture(self):
        for text in (
            "send an email",
            "delete my inbox",
            "explain how Gmail works",
            "post to instagram",
            "write a reply",
            "what is my email address?",
        ):
            self.assertIsNone(self.brain.mail_conversation.handle(text, 0))
        self.client.uid.assert_not_called()

    def test_replay_and_double_submit(self):
        with ThreadPoolExecutor(6) as pool:
            claims = list(pool.map(self.memory.claim_chat_request, ["face"] * 12))
        self.assertEqual(sum(claims), 1)
        reopened = Memory(self.path)
        self.addCleanup(reopened.close)
        self.assertFalse(reopened.claim_chat_request("face"))
        self.memory.save_turn("send invoice", "It's waiting for review.", "text")
        self.assertEqual(self.ask("say that again")["reply"], "It's waiting for review.")

    def test_stopped_reply_waiting_for_audio_lock_stays_silent(self):
        from zeno import ears
        with patch("zeno.ears._should_speak", return_value=True), patch("zeno.ears._reply_lock"), \
             patch("zeno.voice.playback_epoch", side_effect=[1, 2]), patch("zeno.voice.speak") as speak:
            ears._speak_reply(self.brain, "Stale reply.")
            speak.assert_not_called()

    def test_voice_reconciliation_and_interruption(self):
        for request, stream, final, expected in (
            ("Tell me more", "Here's the update. Tomorrow. ", "Here's the update. Friday.",
             ["Here's the update.", "Tomorrow.", "Correction, Friday."]),
            ("Check sales", "All clear. All clear. ", "All clear. All clear. No issues.",
             ["All clear.", "No issues."]),
            ("Repeat it twice", "All clear. All clear. ", "All clear. All clear.",
             ["All clear.", "All clear."]),
        ):
            with patch("zeno.ears._speak_reply") as speech:
                speaker = EarlySpeech(self.brain, request)
                speaker.feed(stream)
                speaker.finish(final, wait=True)
                self.assertEqual([c.args[1] for c in speech.call_args_list], expected)
        with patch("zeno.ears._speak_reply") as speech, patch("zeno.voice.playback_epoch", return_value=1) as epoch:
            speaker = EarlySpeech(self.brain, "news")
            epoch.return_value = 2
            speaker.feed("Discard this. ")
            speaker.finish("Discard this. Also this.", wait=True)
            speech.assert_not_called()

    def test_ten_turns_through_stream_and_playback_queue(self):
        from zeno import ears

        heard = []
        def render(text, profile, emit):
            path = self.path.parent / f"{len(heard)}-{id(text)}.sample"
            path.write_text(text, encoding="utf-8")
            emit(path)
            return 1

        def play(path):
            heard.append(path.read_text(encoding="utf-8"))
            return True

        with patch.object(ears, "_should_speak", return_value=True), patch(
            "zeno.voice.synthesize_stream", side_effect=render
        ), patch("zeno.voice.play_wav", side_effect=play):
            expected = []
            for i in range(10):
                question = f"What happened on case {i}?"
                opening = ("Absolutely!", "Sure, Boss.")[i % 2]
                line = f"Case {i} is waiting for review."
                stream = EarlySpeech(self.brain, question)
                stream.feed(opening + " ")
                stream.feed(line + " " + line + " ")
                stream.finish(opening + " " + line + " " + line, wait=True)
                expected.append(line)
                self.assertEqual(heard, expected)
                self.assertEqual(dialogue.drop_echo(question, opening + " " + question + " " + line),line)
        self.assertEqual(dialogue.drop_echo("Can this work?", "Absolutely!"), "Absolutely!")
        self.assertEqual(dialogue.drop_echo("Repeat this", "Sure. Test."), "Sure. Test.")

    def test_echo_and_quotes(self):
        request = "Why does the moon shine?"
        self.assertEqual(
            dialogue.drop_echo(request, request + " It reflects sunlight."), "It reflects sunlight."
        )
        self.assertEqual(
            dialogue.drop_echo("repeat this phrase", "repeat this phrase. Fine."),
            "repeat this phrase. Fine.",
        )
        early = EarlySpeech(self.brain, request)
        early.feed(request + " It reflects sunlight. ")
        self.assertFalse(early.finish("It reflects sunlight."))
        self.assertFalse(early.streamed)

    def test_alert_baseline_replay_restart_and_pause(self):
        from zeno import mail_watch

        clock = self.enterContext(patch.object(mail_watch, "time"))
        clock.time.return_value = 100
        self.client.response.side_effect = lambda name: (name, [b"13" if name == "UIDNEXT" else b"1"])
        self.assertIsNone(mail_watch.update(self.memory, "poll"))
        self.client.select.assert_not_called()
        self.assertEqual(mail_watch.update(self.memory, "enable")["pending"], 0)
        self.assertIsNone(mail_watch.update(self.memory, "poll"))
        self.ids = b"12 13 13 15"
        clock.time.return_value = 401
        state = mail_watch.update(self.memory, "poll")
        self.assertEqual(state["pending"], 2)
        self.assertNotIn("user", state)
        self.assertNotIn("account", state)
        reopened = Memory(self.path)
        self.addCleanup(reopened.close)
        clock.time.return_value = 701
        self.assertEqual(mail_watch.update(reopened, "poll")["pending"], 2)
        self.client.uid.side_effect = OSError("secret")
        clock.time.return_value = 1001
        failed = mail_watch.update(reopened, "poll")
        self.assertTrue(failed["issue"])
        self.assertNotIn("secret", str(failed))
        self.assertEqual(failed["checked"], 701)
        with self.assertRaises(mail_watch.MailError):
            mail_watch.update(reopened, "ack", state["revision"])
        self.assertEqual(mail_watch.update(reopened, "ack", failed["revision"])["pending"], 0)
        self.assertFalse(mail_watch.update(reopened, "pause")["enabled"])
        clock.time.return_value = 9999
        self.assertIsNone(mail_watch.update(self.memory, "poll"))

    def test_quiet_digest_replays_100_arrivals_through_outage(self):
        from zeno import mail_watch
        self.client.response.side_effect = lambda name: (name, [b"1"])
        with patch.object(mail_watch, "time") as clock, patch.object(mail_watch, "datetime") as local:
            local.now.return_value.hour = 22
            clock.time.return_value = 100
            mail_watch.update(self.memory, "enable")
            self.ask("quiet gmail alerts at night", channel="voice")
            self.assertTrue(mail_watch.status(self.memory)["quiet"])
            for i in range(1, 11):
                clock.time.return_value += 4000
                self.ids = b" ".join(str(n).encode() for n in range(1, i * 10 + 1))
                self.client.uid.side_effect = OSError() if i == 4 else self.uid
                state = mail_watch.update(self.memory, "poll")
            self.assertEqual(state["pending"], 100)
            local.now.return_value.hour = 8
            self.assertFalse(mail_watch.status(self.memory)["quiet"])
            clock.time.return_value += 4000
            self.assertEqual(mail_watch.update(self.memory, "poll")["alert"], state["alert"])
            self.assertIn("100 new", self.ask("gmail digest")["reply"])

    def test_changed_account_pauses_watch(self):
        from zeno import mail_watch

        self.client.response.side_effect = lambda name: (name, [b"2"])
        state = mail_watch.update(self.memory, "enable")
        self.cfg.return_value["user"] = "another"
        with patch.object(mail_watch, "time") as clock:
            clock.time.return_value = state["checked"] + 301
            self.assertFalse(mail_watch.update(self.memory, "poll")["enabled"])
        self.client.uid.assert_not_called()

    def test_alert_controls_and_private_replay(self):
        self.client.response.side_effect = lambda name: (name, [b"13" if name == "UIDNEXT" else b"1"])
        self.assertEqual(self.ask("enable Gmail alerts")["status"], "done")
        self.assertIn("enabled", self.ask("gmail status")["reply"])
        self.assertIn("paused", self.ask("pause Gmail alerts", channel="voice")["reply"])
        self.memory.save_turn("earlier", "stale reply", "text")
        self.ask("check my inbox")
        self.assertNotIn("stale reply", self.ask("say that again")["reply"])

    def test_correction_does_not_replay_stale_answer(self):
        self.memory.save_turn("Suggest a colour", "Aqua is a good choice.", "text")
        self.model.side_effect = None
        self.model.return_value = {"content": "Aqua is a good choice."}
        message = "Actually, I meant something warmer."
        answer = self.ask(message)
        self.assertEqual(answer["status"], "clarify")
        self.assertNotIn("Aqua", answer["reply"])
        self.assertEqual(self.model.call_args.args[0].count(message), 1)

    def test_turn_diagnostics_exclude_user_and_tool_content(self):
        from zeno.providers.router import route_observer
        from zeno.turn_lifecycle import record_tool

        def fake_handle(text):
            route_observer.get()("gpu_primary", "unavailable", 25)
            route_observer.get()("ollama-local", "answered", 80)
            return record_tool(self.memory, "crm_pipeline", lambda: "Private tool result")

        with patch.object(self.brain, "handle", side_effect=fake_handle):
            result = self.ask("Private input")
        self.assertNotIn("Private", str(result["trace"]))
        self.assertEqual(result["trace"]["tools"][0]["name"], "crm_pipeline")
        self.assertEqual([x["status"] for x in result["trace"]["routes"]], ["unavailable", "answered"])

    def test_dashboard_real_entry(self):
        server = dashboard.serve_async(self.brain, port=0)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = "http://127.0.0.1:" + str(server.server_port)
        token = re.search('name="zeno-token" content="([^"]+)"', requests.get(url, timeout=5).text)[1]
        body = {"text": "check my inbox", "request_id": "cafe"}
        headers = {"X-Zeno-Token": token}
        self.assertEqual(requests.get(url + "/api/mail-watch", timeout=5).status_code, 401)
        self.assertFalse(
            requests.get(url + "/api/mail-watch", headers=headers, timeout=5).json()["enabled"]
        )
        result = requests.post(url + "/api/chat", headers=headers, json=body, timeout=5)
        self.assertIn("Order 12", result.json()["reply"])
        self.assertEqual(
            requests.post(url + "/api/chat", headers=headers, json=body, timeout=5).status_code, 409
        )
        self.client.select.assert_called_once()
