"""Interactive entry points with isolated data and offline provider doubles."""
import unittest
from unittest.mock import patch

from tests import test_app_conversation as fixtures
from zeno import assistant_router as router, workstation
from zeno.app_conversation import NAMES


REQUESTS = {
    "mail.priority": "Is there anything important waiting in my email?",
    "instagram.threads": "Who has messaged us on Instagram lately?",
    "woocommerce.orders": "What were my last few orders on WooCommerce?",
    "supplier.delivery": "Which suppliers still owe us a delivery?",
    "spotify.devices": "What devices can I play Spotify on?",
    "woocommerce.processing": "Do I have any orders I still need to ship?",
    "smart_home.lights": "Are any of my lights still on?",
    "smart_home.entities": "What devices are connected to Home Assistant?",
    "discord.servers": "Which Discord servers am I in?",
    "discord.bot": "Is the Discord bot running right now?",
    "tuya.states": "Which devices do I have on Tuya?",
    "broker.positions": "What am I holding on Alpaca?",
    "broker.account": "How much cash do I have in my Alpaca account?",
    "android.info": "Which Android version is my phone running?",
    "workspace.drive": "Which files have I recently modified on Google Drive?",
    "workspace.calendar": "What meetings do I have coming up?",
    "workspace.tasks": "What do I still have left on Google Tasks?",
    "instagram.profile": "How many followers have I got on Instagram?",
    "instagram.media": "What have I posted lately on Instagram?",
    "instagram.comments": "Who commented on my latest Instagram post?",
    "mail.list": "Have I got any new emails?",
}


class PersonalAssistant(unittest.TestCase):
    def setUp(self):
        self.case = c = fixtures.AppTests("test_catalog_dashboard_and_voice")
        c.setUp()
        self.addCleanup(c.doCleanups)
        self.m = c.brain.memory
        self.ask = c.ask
        root = self.m.db_path.parent
        self.enterContext(patch.object(workstation, "REMINDERS_FILE", root / "reminders.json"))
        self.enterContext(patch.object(workstation, "CALENDAR_FILE", root / "calendar.json"))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("No network")))
        self.enterContext(patch.object(c.brain, "handle", side_effect=AssertionError("Unexpected fallback")))

    def test_interactive(self):
        self.assertEqual(set(NAMES) | {"supplier"}, {item.app for item in router.catalog().values()})
        thread = self.m.create_thread()["id"]
        for expected, phrase in REQUESTS.items():
            self.case.fixture.workspace.return_value = "fake" if expected.startswith("workspace.") else ""
            for channel in ("text", "voice"):
                for prefix in ("", "Could you please ", "Hey Zeno, ", "Zeno, please "):
                    with self.subTest(expected=expected, channel=channel, prefix=prefix):
                        turn = self.ask(prefix + phrase, channel=channel, thread_id=thread)
                        self.assertEqual(turn.get("trace", {}).get("operation"), expected, turn.get("reply"))
                        self.assertEqual(turn["status"], "done", turn["reply"])
                        self.assertTrue(turn["private_result"])
        self.assertEqual(self.m.thread_turns(thread), [])
        self.assertFalse(self.m.pending_approvals())
        self.case.fixture.model.assert_not_called()

    def test_priority_preserves_private_selection(self):
        self.case.fixture.workspace.return_value = "configured"
        pick = self.ask(REQUESTS["mail.priority"])
        self.assertEqual(pick["status"], "clarify")
        self.assertIn("IMAP priority mail", pick["reply"])
        rows = [("x", "Ada", "Greetings", ""), ("y","Max", "Payment failed for item", "")]
        with patch("zeno.mail_reader.read", side_effect=[("identity", rows, False), "Preview"]) as lookup:
            answer = self.ask("check IMAP priority mail")
            self.assertEqual(answer["trace"]["items"], 1)
            self.assertNotIn("Greetings", answer["reply"])
            self.assertNotIn("Payment", answer["spoken_reply"])
            self.ask("read the first email")
            self.assertEqual(lookup.call_args.kwargs["selection"], ("identity", "y"))

    def test_phone_owner_only(self):
        from zeno.connect.chat import make_thread_chat
        chat = make_thread_chat(self.m, None, owner_access=lambda _: False)
        for phrase in REQUESTS.values():
            with self.subTest(phrase=phrase):
                self.assertRegex(chat({"tier":"control"}, phrase), r"owner phone|on the PC")
        self.assertFalse(self.case.calls)
        self.assertFalse(self.case.fixture.client.uid.called)

    def test_explicit_scoped_specialists_and_followups(self):
        from zeno import agents
        for role, phrase, expected in (
            ("sales", "show recent store orders", "woocommerce.orders"),
            ("operator", "check my inbox", "mail.list"),
            ("trader", "show my Alpaca positions", "broker.positions"),
            ("marketer", "show my Instagram posts", "instagram.media"),
        ):
            turn = self.ask(f"Ask {role} to {phrase}", channel="voice")
            self.assertEqual(turn["trace"]["operation"], expected, turn)
            self.assertEqual(turn["trace"]["specialist"], role)
            self.assertEqual(turn["status"], "done")
            if role == "sales":
                self.assertEqual(self.ask("Which ones need shipping?")["trace"]["operation"],
                                 "woocommerce.processing")
        self.assertEqual(self.ask("Who commented?")["trace"]["operation"], "instagram.comments")
        count = len(self.case.calls)
        agents.set_agent_enabled("sales", False, data_dir=self.m.db_path.parent)
        for prefix in ("Ask trader to ", "Ask sales to "):
            turn = self.ask(prefix + "show recent store orders")
            self.assertEqual(turn["status"], "failed")
        self.assertEqual(len(self.case.calls), count)
        self.assertFalse(self.m.recent_turns())
        self.case.fixture.model.assert_not_called()

    def test_self_help_and_private_day(self):
        from zeno import assistant_help
        self.assertEqual(set(assistant_help.GUIDE), set(NAMES))
        for key, name in NAMES.items():
            answer = self.ask(f"How do I set up {name}?")
            self.assertIn(assistant_help.GUIDE[key], answer["reply"])
            self.assertIn("connection", answer["reply"])
        self.assertIn("microphone", self.ask("Why isn't my mic working?")["reply"])
        self.assertFalse(self.case.calls)
        workstation.add_reminder("Private errand", 0)
        answer = self.ask("What's my day looking like?", channel="voice")
        self.assertIn("Private errand", answer["reply"])
        self.assertNotIn("errand", answer["spoken_reply"])
        self.assertFalse(self.m.recent_turns())

    def test_routine_resolves_only_saved_reads(self):
        for command in ("delete my orders", "open calculator", "turn off the lights",
                        "check my inbox and approve 1", "send a discord message"):
            self.assertEqual(self.ask("When I say after lunch, " + command)["status"], "clarify")
        saved = self.ask("When I say after lunch, check my inbox and show my Spotify devices")
        self.assertEqual(saved["status"], "done", saved)
        from zeno.memory import Memory
        from contextlib import closing
        with closing(Memory(self.m.db_path)) as restarted:
            self.assertEqual(restarted.workspace_items("personal_routine")[0]["name"], "after lunch")
        answer = self.ask("after lunch", channel="voice")
        self.assertEqual(answer["trace"]["items"], 2, answer)
        self.case.fail_http = True
        self.assertEqual(self.ask("after lunch")["status"], "partial")
        self.assertEqual(self.ask("forget routine after lunch")["status"], "done")
        self.assertFalse(self.m.workspace_items("personal_routine"))

    def test_do_not_infer_reads(self):
        for text in ("delete my orders", "Don't check Instagram messages", "who invented Gmail",
                     "show my emails and forward them", "send my mail to someone",
                     "which orders on WooCommerce should I refund", "open Gmail",
                     "tell me how to build a Spotify player", "check my order 12 and refund it",
                     "check Instagram and Gmail", "show my latest Discord servers then reboot",
                     "is the weather nice", "what's a smart home device"):
            self.assertEqual(router.canonical(text), text)

    def test_ambiguous_private_data_does_not_leave_chat(self):
        turn = self.ask("Summarize my Instagram messages about my refund")
        self.assertEqual(turn["status"], "clarify")
        self.assertIn("Show Instagram conversations", turn["reply"])
        self.assertFalse(self.case.calls)
        self.assertFalse(self.m.recent_turns())

    def test_personal_list_spreadsheet_and_one_off_brief(self):
        from openpyxl import load_workbook
        for channel in ("voice", "text"):
            self.ask("Add brown rice to my shopping list", channel=channel)
        view = self.ask("What's on my shopping list?")
        self.assertEqual(view["trace"]["items"], 1)
        self.assertNotIn("rice", view["spoken_reply"])
        with patch("zeno.config.DATA_DIR", self.m.db_path.parent):
            saved = self.ask("Export my shopping list to Excel")
            self.assertEqual(saved["status"], "done")
            file = next((self.m.db_path.parent / "artifacts").glob("shopping-*.xlsx"))
            book = load_workbook(file)
            self.assertEqual(book.active["A2"].value, "brown rice")
            book.close()
        self.ask("Remove brown rice from my shopping list")
        self.assertIn("empty", self.ask("Show my shopping list")["reply"])
        turn = self.ask("Check my inbox and show my Spotify devices")
        self.assertEqual(turn["trace"]["items"], 2, turn)
        self.assertNotIn("Order 12", turn["spoken_reply"])
        self.assertFalse(self.m.recent_turns())
