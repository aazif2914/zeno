import ssl
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tests.test_connect_gateway import _WsClient
from zeno.connect import protocol
from zeno.connect.away import AwayChat
from zeno.connect.server import ConnectGateway


class AwayTests(unittest.TestCase):
    def test_paired_chat_over_tls_and_isolation(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        away = AwayChat(root / "notes.db")
        gateway = ConnectGateway(root / "devices.json", chat_handler=away)
        self.addCleanup(gateway.stop)
        pairing = gateway.start("127.0.0.1", port=0, allow_loopback=True)
        ctx = ssl.create_default_context(cafile=str(root / "connect-tls" / "cert.pem"))
        c = _WsClient("127.0.0.1", pairing["port"], ctx)
        self.addCleanup(c.close)
        self.assertTrue(c.recv()["payload"]["tls"])
        c.send(protocol.build("pair", {"code":pairing["url"].split("pair=")[1].split("&")[0]}))
        device = c.recv()["payload"]
        self.assertEqual(device["tier"], "chat")

        def ask(text):
            c.send(protocol.build("chat", {"text":text}))
            return c.recv()["payload"]["text"]

        with patch("zeno.connect.away.call_ollama", return_value={"content":"Good morning."}) as model:
            self.assertIn("வணக்கம்",ask("வணக்கம்"))
            self.assertIn("can't access",ask("என் மின்னஞ்சல்களைக் காட்டு"))
            self.assertIn("Saved", ask("Remember that my project is Atlas"))
            self.assertIn("Atlas", ask("show my away notes"))
            self.assertIn("can't access", ask("Who messaged me on Instagram lately?"))
            self.assertIn("can't access", ask("read my business brief"))
            self.assertIn("Saved", ask("remind me in 1 minute to collect Atlas"))
            restarted = AwayChat(root / "notes.db")
            self.assertNotIn("Atlas", restarted({"id":"other"}, "show away reminders"))
            self.assertIn("No matching", restarted({"id":"other"}, "cancel away reminder 1"))
            with patch("zeno.connect.away.time.time", return_value=2100000000):
                with patch.object(gateway, "push", return_value=False):
                    restarted.notify_due(gateway)
                restarted.notify_due(gateway)
                self.assertEqual(c.recv()["type"], "notice")
                restarted.notify_due(gateway)
                self.assertIn("collect Atlas", ask("show away reminders"))
                self.assertIn("Cleared", ask("acknowledge away reminder 1"))
                self.assertIn("No Away", ask("show away reminders"))
            self.assertFalse(model.called)
            self.assertEqual(ask("Hello"), "Good morning.")
            self.assertIn("Atlas", model.call_args.args[1])
            again = AwayChat(root / "notes.db")
            self.assertNotIn("Atlas", again({"id":"other"}, "show my away notes"))
            self.assertIn("Atlas", again({"id":device["device_id"]}, "show my away notes"))
            model.side_effect = RuntimeError("sensitive")
            self.assertIn("unavailable", ask("Hello"))
            self.assertIn("cleared", ask("Erase away history"))
            self.assertNotIn("Atlas", ask("show my away notes"))
