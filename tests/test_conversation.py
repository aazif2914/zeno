import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import requests

from zeno import config, emotion
from zeno.brain import Brain
from zeno.conversation import run_turn
from zeno.memory import Memory
from zeno.providers import opencode_service
from zeno.providers.base import ProviderError


class ConversationTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.enterContext(patch.object(config, "CONFIG_DIR", Path(folder.name) / "config"))
        self.enterContext(patch.object(emotion, "_STATE_PATH", Path(folder.name) / "emotion.json"))
        self.path = Path(folder.name) / "conversation.db"
        self.memory = Memory(self.path)
        self.addCleanup(self.memory.close)
        self.brain = Brain(self.memory)
        self.addCleanup(self.brain.second_brain.close)

    def test_punctuated_greetings_and_yes_use_their_own_conversation(self):
        old = self.memory.create_thread()["id"]
        thread = self.memory.create_thread()["id"]
        self.memory.set_active_conversation(old)
        self.memory.save_turn("Hello!", "Good to see you.", "text", thread_id=old)
        with patch("zeno.brain.call_brain", return_value={"content": "I’ll keep it concise."}) as model:
            first = run_turn(self.brain, "Hello there!", "text", thread_id=thread)
            repeated = run_turn(self.brain, "Hey, Zeno!", "text", thread_id=thread)
            self.assertRegex(first["reply"], r"^Good (morning|afternoon|evening)\.")
            self.assertIn("here", repeated["reply"])
            model.assert_not_called()
            self.memory.save_turn("Help me revise the intro.", "Do you want a shorter version?", "text",
                                  thread_id=thread)
            followup = run_turn(self.brain, "yes", "text", thread_id=thread)
        self.assertEqual(followup["reply"], "I’ll keep it concise.")
        prompt = model.call_args.args[0]
        self.assertIn("Do you want a shorter version?", prompt)
        self.assertTrue(prompt.endswith("\nyes"))

    def test_brief_social_cues_do_not_swallow_a_correction_or_question(self):
        cases = (
            ("I passed. What now?", "Pick your next milestone."),
            ("I meant Zeno, tell me more.", "We can plan a short demonstration."),
            ("Actually, make that about the prototype.", "Show the prototype handling a real request."),
        )
        with patch("zeno.brain.call_brain", side_effect=[{"content": answer} for _, answer in cases]) as model:
            for message, expected in cases:
                with self.subTest(message=message):
                    reply = run_turn(self.brain, message, "text")["reply"]
                    self.assertIn(message, model.call_args.args[0])
                    self.assertEqual(reply, expected)
        self.assertEqual(model.call_count, len(cases))
        self.assertIn("changes a detail or corrects a misunderstanding", model.call_args.args[0])

    def test_model_failure_explains_what_happened_and_what_to_try(self):
        config.set_interaction({"local_only": True})
        with patch("zeno.providers.ollama.requests.Session.post", side_effect=requests.Timeout("internal fixture")):
            turn = run_turn(self.brain, "Rewrite my introduction.", "text")
        self.assertEqual(turn["status"], "failed")
        self.assertEqual(turn["delivery"], "gentle")
        self.assertIn("took too long", turn["reply"])
        self.assertIn("Models", turn["reply"])
        self.assertNotIn("internal fixture", turn["reply"])
        self.assertEqual(self.memory.recent_turns()[0]["status"], "failed")

    def test_offline_correction_passes_prior_messages_in_their_roles(self):
        config.set_interaction({"local_only": True})
        thread = self.memory.create_thread()["id"]
        original = "The Orchid lamp is blue. Keep its name in the tagline."
        offer = "Would you like a one-line tagline?"
        self.memory.save_turn(original, offer, "text", thread_id=thread)
        with patch("zeno.providers.ollama.requests.Session.post") as post:
            post.return_value.status_code = 200
            post.return_value.json.return_value = {"capabilities":["completion"]}
            stream = post.return_value.__enter__.return_value
            stream.status_code = 200
            stream.iter_lines.return_value = [b'{"message":{"content":"Amber glow from Orchid."},"done":true}']
            turn = run_turn(self.brain, "Yes. Actually, make it amber.", "text", thread_id=thread)
        self.assertEqual(turn["reply"], "Amber glow from Orchid.")
        self.assertTrue(post.call_args_list[0].args[0].endswith("/api/show"))
        self.assertEqual(set(post.call_args_list[0].kwargs["json"]),{"model"})
        self.assertEqual(post.call_args.kwargs["json"]["messages"][-3:], [
            {"role": "user", "content": original},
            {"role": "assistant", "content": offer},
            {"role": "user", "content": "Yes. Actually, make it amber."},
        ])

    def test_voice_memory_survives_a_reopen_and_explicit_recall_works_offline(self):
        with patch("zeno.brain.call_brain", return_value={"content": "I'll keep that in mind."}):
            run_turn(self.brain, "My Atlas prototype is mint green.", "voice")
        reopened = Memory(self.path)
        self.addCleanup(reopened.close)
        with patch("zeno.brain.call_brain") as model:
            reply = run_turn(Brain(reopened), "What did I say about Atlas?", "text")["reply"]
        self.assertIn("mint green", reply)
        model.assert_not_called()

    def test_recent_exchange_is_sent_to_the_model_on_followup(self):
        with patch("zeno.brain.call_brain", return_value={"content": "We could try cyan."}) as model:
            run_turn(self.brain, "Pick a color for my Atlas prototype.", "text")
            run_turn(self.brain, "What would you pair it with?", "text")
        prompt = model.call_args.args[0]
        self.assertIn("We could try cyan.", prompt)
        self.assertIn("CURRENT REQUEST", prompt)

    def test_credentials_are_excluded_from_conversation(self):
        with patch("zeno.config.set_key"):
            result = run_turn(self.brain, "Hey Zeno, keys set openai test-secret", "text")
        self.assertEqual(result["text"], "")
        self.assertEqual(self.memory.recent_turns(), [])
        self.assertNotIn("test-secret", str(self.memory.recent_audit()))

    def test_thread_followup_uses_open_conversation_and_file_text(self):
        first = self.memory.create_thread()["id"]
        second = self.memory.create_thread()["id"]
        self.memory.save_turn("Other project", "Other project reply", "text", thread_id=first)
        self.memory.save_turn("Jupiter project", "Jupiter project reply", "voice", thread_id=second)
        attachment = {"name": "plan.txt", "text": "Launch checklist includes a violet cable."}
        with patch("zeno.brain.call_brain", return_value={"content": "Check the cable [S1]."}) as model:
            turn = run_turn(self.brain, "Review the plan", "text", thread_id=second, attachments=[attachment])
        prompt = model.call_args.args[0]
        self.assertIn(attachment["text"], prompt)
        self.assertIn("Jupiter project reply", prompt)
        self.assertNotIn("Other project reply", prompt)
        self.assertEqual(turn["attachment_names"], ["plan.txt"])
        saved = self.memory.thread_turns(second)[-1]
        self.assertEqual(saved["id"], turn["id"])
        self.assertEqual(saved["attachment_names"], ["plan.txt"])
        self.assertNotIn(attachment["text"], str(saved))

    def test_web_lookup_can_return_sources_without_a_model(self):
        with patch("zeno.brain.scout", return_value=[
            {"title": "SQLite", "url": "https://example.test/sqlite", "snippet": "An embedded database."}
        ]), patch("zeno.brain.call_brain", side_effect=ProviderError("unavailable", "test")):
            reply = self.brain.handle("look up SQLite")
        self.assertIn("An embedded database.", reply)
        self.assertIn("https://example.test/sqlite", reply)

    def test_open_code_text_uses_the_selected_model_in_the_generation_request(self):
        with patch.object(opencode_service, "discover_service_url", return_value="http://localhost"), \
             patch.object(opencode_service, "service_auth", return_value=None), \
             patch.object(opencode_service, "_session_call") as session, \
             patch.object(opencode_service.requests, "post") as post:
            post.return_value.status_code = 200
            post.return_value.json.return_value = {"text": "Standing by."}
            result = opencode_service.call_service("A test", None, "example/chat-model")
        self.assertEqual(post.call_args.kwargs["json"]["model"],
                         {"providerID": "example", "id": "chat-model"})
        self.assertEqual(result["model"], "example/chat-model")
        session.assert_not_called()
