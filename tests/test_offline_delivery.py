import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from zeno import config
from zeno.brain import Brain
from zeno.conversation import run_turn
from zeno.memory import Memory
from zeno.private_text import mask_secrets
from zeno.providers import router
from zeno.providers.base import ProviderError, collect_reply, reply_text_sink
from zeno.speech_stream import EarlySpeech


class OfflineDeliveryTests(unittest.TestCase):
    def test_brief_ollama_paths_for_short_voice_and_text_questions(self):
        with TemporaryDirectory(ignore_cleanup_errors=True) as tmp, \
             patch.object(config, "CONFIG_DIR", Path(tmp) / "config"), \
             patch.object(router, "call_ollama", return_value={"content": "The moon reflects sunlight."}) as local, \
             patch.object(router, "call_direct") as direct, patch.object(router, "call_service") as service:
            config.set_interaction({"local_only": True})
            memory = Memory(Path(tmp) / "test.db")
            brain = Brain(memory)
            try:
                run_turn(brain, "Why does the moon shine?", "voice")
                self.assertEqual(local.call_args.kwargs, {"brief_voice": True})
                self.assertIn("Answer directly", local.call_args.args[1])
                run_turn(brain, "Where does that come from?", "voice")
                self.assertEqual(local.call_args.kwargs, {"brief_voice": True})
                self.assertTrue(local.call_args.args[0].endswith("Current request: Where does that come from?"))
                self.assertIn("The moon reflects sunlight.", local.call_args.args[0])
                run_turn(brain, "Explain in detail why the moon shines.", "voice")
                self.assertEqual(local.call_args.kwargs, {})
                run_turn(brain, "How do I make tea?", "voice")
                self.assertEqual(local.call_args.kwargs, {})
                run_turn(brain, "Why does the moon shine?", "text")
                self.assertTrue(local.call_args.kwargs["brief_text"])
                self.assertEqual(local.call_args.args[0], "Why does the moon shine?")
                self.assertIn("at most two short sentences", local.call_args.args[1])
                run_turn(brain, "Explain in detail why the moon shines.", "text")
                self.assertEqual(local.call_args.kwargs, {})
                direct.assert_not_called()
                service.assert_not_called()
            finally:
                brain.second_brain.close()
                memory.close()

    def test_auto_uses_local_after_the_cloud_routes_fail(self):
        offline = {"content": "Hello from Zeno.", "model": "qwen3.5:0.8b", "via": "ollama-local"}
        with patch.object(router, "resolve_key", return_value=""), \
             patch.object(router, "load_settings", return_value={"mode": "auto"}), \
             patch.object(router, "interaction_settings", return_value={"prefer_ollama": False}), \
             patch.object(router, "call_service", side_effect=ProviderError("unavailable", "offline")), \
             patch.object(router, "call_local", side_effect=ProviderError("unavailable", "offline")), \
             patch.object(router, "call_ollama", return_value=offline) as fallback:
            reply = router.call_brain("Hi", purpose="chat")
            self.assertEqual(reply["via"], "ollama-local")
            fallback.assert_called_once()
            with self.assertRaises(ProviderError):
                router.call_brain("Fix my code", purpose="complex")
            self.assertEqual(fallback.call_count, 1)

    def test_prefer_ollama_takes_no_remote_calls_for_a_short_question(self):
        with patch.object(router, "load_settings", return_value={}), \
             patch.object(router, "interaction_settings", return_value={"prefer_ollama": True}), \
             patch.object(router, "resolve_key") as key, \
             patch.object(router, "call_ollama", return_value={"content": "Ready."}) as fallback:
            router.call_brain("Hello", purpose="chat")
            fallback.assert_called_once()
            key.assert_not_called()

    def test_partial_stream_is_kept_and_first_sentence_speaks_before_end(self):
        began = threading.Event()
        played = []

        def play(_, text, __):
            played.append(text)
            began.set()

        speech = EarlySpeech(object(), "What's next?")
        context = reply_text_sink.set(speech.feed)
        def events():
            yield "We can start with the outline. "
            self.assertTrue(began.wait(2))
            yield "Then we can fill it in."
            raise ConnectionError("Network interrupted")
        with patch("zeno.ears._speak_reply", side_effect=play):
            try:
                reply = collect_reply(events(), "example", "fixture")
                self.assertTrue(reply["incomplete"])
            finally:
                reply_text_sink.reset(context)
            self.assertTrue(speech.finish(reply["content"], wait=True))
        self.assertEqual(played, ["We can start with the outline.", "Then we can fill it in."])

    def test_provider_boundary_masks_common_credentials(self):
        for value in ("Password: secret-for-a-fixture", "Bearer another-fake-secret",
                      "OTP is 123456", "Card: 4111 1111 1111 1111"):
            self.assertIn("hidden]", mask_secrets(value))
        self.assertEqual(mask_secrets("What is the date today?"), "What is the date today?")
