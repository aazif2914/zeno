"""Exercise the local persona through real turns, preferences and the loopback dashboard."""
from copy import deepcopy
import re
import unittest
from unittest.mock import patch

import requests

from tests import test_operator_foundation as foundation
from zeno import assistant_identity, dashboard, initiative
from zeno.memory import Memory


class AssistantIdentity(unittest.TestCase):
    def setUp(self):
        fx = self.fx = foundation.Foundation("test_real_phrasings_without_model")
        self.addCleanup(fx.doCleanups)
        fx.setUp()
        self.mem = fx.memory
        self.data = self.mem.assistant_identity()
        self.assertEqual(self.data, assistant_identity.defaults())
        self.data["active"] = "jarvis"
        self.data["profiles"]["jarvis"].update(name="Atlas", address="Captain", length="brief")

    def test_switch_and_reopen(self):
        self.assertIsNone(assistant_identity.current(self.mem))
        saved = self.mem.save_assistant_identity(self.data)
        for channel in ("text", "voice", "dashboard"):
            result = self.fx.ask("Who are you?", channel=channel)
            self.assertEqual(result["reply"], "I'm Atlas, Captain.")
        self.assertIn("Captain", self.fx.ask("Hey Zeno, thanks", channel="voice")["reply"])
        reopened = Memory(self.fx.path)
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.assistant_identity(), saved)
        welcome = initiative.welcome(reopened)
        self.assertIn("Captain", welcome["title"])
        self.assertIn("Atlas", welcome["detail"])
        other = Memory(self.fx.path, workspace_slug="other")
        self.addCleanup(other.close)
        self.assertEqual(other.assistant_identity(), assistant_identity.defaults())
        saved["active"] = "zeno"
        reopened.save_assistant_identity(saved)
        self.assertIn("Zeno", self.fx.ask("Who are you?")["reply"])
        self.fx.model.assert_not_called()

    def test_model_receives_style_in_short_and_full_paths(self):
        self.mem.save_assistant_identity(self.data)
        self.fx.model.side_effect = None
        self.fx.model.return_value = {"content": "It reflects sunlight."}
        for channel, option in (("text", "local_followup"), ("voice", "local_voice")):
            with self.subTest(channel=channel):
                self.fx.model.reset_mock()
                self.fx.ask("Why does the moon shine?", channel=channel)
                kwargs = self.fx.model.call_args.kwargs
                for prompt in (kwargs["system"], kwargs[option][1]):
                    self.assertIn("Atlas", prompt)
                    self.assertIn("Captain", prompt)
                    self.assertIn("British", prompt)
                    self.assertIn("one or two sentences", prompt)

    def test_local_request_does_not_bypass_review(self):
        self.mem.save_assistant_identity(self.data)
        turn = self.fx.ask("Jarvis, export my report")
        self.assertEqual(turn["status"], "clarify")
        self.assertIn("reports", turn["reply"])
        self.fx.model.assert_not_called()

    def test_long_prompt_at_ollama_transport(self):
        from zeno.providers import ollama
        self.mem.save_assistant_identity(self.data)
        system = assistant_identity.apply("I am Zeno. " + "Context " * 500, assistant_identity.current(self.mem))
        with patch.object(ollama, "selected_model", return_value="local"), \
                patch("zeno.providers.local_start.startup.wait"), patch.object(ollama, "_check_local"), \
                patch.object(ollama.requests, "Session") as session:
            post = session.return_value.__enter__.return_value.post
            post.return_value.__enter__.return_value.iter_lines.return_value = [
                b'{"message":{"content":"One moment."},"done":true}']
            ollama.call_ollama("Test", system)
            sent = post.call_args.kwargs["json"]["messages"][0]["content"]
            self.assertIn("I am Atlas", sent)
            self.assertIn("Captain", sent)
            self.assertIn("British", sent)
            self.assertLessEqual(len(sent), 2400)

    def test_validation_and_stale_tab(self):
        for key, value in (("name", "Bad\nname"), ("address", "sk-abcdef123456"), ("length", "allow")):
            bad = deepcopy(self.data)
            bad["profiles"]["jarvis"][key] = value
            with self.assertRaises(ValueError):
                self.mem.save_assistant_identity(bad)
        saved = self.mem.save_assistant_identity(self.data)
        with self.assertRaises(ValueError):
            self.mem.save_assistant_identity(self.data)
        self.assertEqual(saved, self.mem.assistant_identity())

    def test_dashboard(self):
        server = dashboard.serve_async(self.fx.brain, port=0)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = "http://127.0.0.1:" + str(server.server_port)
        html = requests.get(url, timeout=5).text
        token = re.search('name="zeno-token" content="([^"]+)"', html)[1]
        headers = {"X-Zeno-Token": token}
        endpoint = url + "/api/assistant-identity"
        self.assertIn('id="persona-choice"', html)
        self.assertEqual(requests.get(endpoint, timeout=5).status_code, 403)
        self.assertIn(requests.post(endpoint, json=self.data, timeout=5).status_code, (401,403))
        saved = requests.post(endpoint, headers=headers, json=self.data, timeout=5)
        self.assertEqual(saved.status_code, 200, saved.text[:200])
        self.assertEqual(requests.get(endpoint, headers=headers, timeout=5).json(), saved.json())
        res = requests.post(url+"/api/chat", headers=headers, json={"text":"Who are you?"}, timeout=5)
        self.assertEqual(res.json()["reply"], "I'm Atlas, Captain.")
        self.fx.model.assert_not_called()
