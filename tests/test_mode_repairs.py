import unittest
from unittest.mock import patch, MagicMock

from zeno.providers import ollama, router
from zeno.providers.base import ProviderError


class ModeTests(unittest.TestCase):
    def setUp(self):
        for key, val in (("load_settings", {"zeno_mode": "local"}),
                         ("interaction_settings", {"local_only": True})):
            self.enterContext(patch.object(router, key, return_value=val))
        self.cloud = self.enterContext(patch.object(router, "call_direct"))
        self.addCleanup(self.cloud.assert_not_called)
        self.enterContext(patch.object(ollama, "selected_model", return_value="test"))
        self.session = self.enterContext(patch.object(ollama.requests, "Session")).return_value.__enter__.return_value

    def test_tool_proposals(self):
        info = MagicMock(status_code=200)
        info.json.return_value = {"capabilities": ["tools"]}
        result = MagicMock()
        result.json.return_value = {"message": {"tool_calls": [
            {"function": {"name": "quote", "arguments": {"ticker": "ABC"}}}]}}
        self.session.post.side_effect = [info, result, info, result]
        reply = router.call_brain("price", tools=[{"name": "quote"}], purpose="heavy")
        self.assertEqual(reply["tool_calls"][0]["arguments"], {"ticker": "ABC"})
        with self.assertRaises(ProviderError):
            router.call_brain("price", tools=[{"name": "other"}])
        self.assertFalse(self.session.trust_env)

    def test_install(self):
        res = self.session.post.return_value
        res.status_code = 200
        res.json.return_value = {"status": "success"}
        with patch("zeno.config.save_ollama_chat_model") as save, patch.object(ollama, "chat_models") as models:
            models.return_value = []
            with self.assertRaises(ValueError):
                ollama.install_default()
            save.assert_not_called()
            models.return_value = [ollama.MODEL]
            self.assertEqual(ollama.install_default(), ollama.MODEL)
            save.assert_called_once_with(ollama.MODEL)
            self.assertFalse(self.session.post.call_args.kwargs["allow_redirects"])
            self.assertEqual(self.session.post.call_args.args[0], "http://127.0.0.1:11434/api/pull")

    def test_local_image(self):
        with patch.object(ollama, "vision_models", return_value=["vision"]):
            self.session.post.return_value.status_code = 200
            self.session.post.return_value.json.return_value = {"capabilities":["vision"], "message": {"content": "text"}}
            self.assertEqual(router.call_brain("read", image_b64="abc")["content"], "text")
            self.assertEqual(self.session.post.call_args.kwargs["json"]["messages"][0]["images"], ["abc"])
        with patch.object(ollama, "vision_models", return_value=[]):
            with self.assertRaises(ProviderError):
                router.call_brain("read", image_b64="abc")



class SpeechContinuityTests(unittest.TestCase):
    def test_long_reply_keeps_last_sentence(self):
        from zeno import ears
        text = "Here is a complete thought. " * 20 + "Remember the final point."
        with patch.object(ears, "_should_speak", return_value=True), patch.object(ears, "_speak_pipelined") as speak:
            ears._speak_reply(object(), text)
            self.assertEqual(" ".join(speak.call_args.args[0]), text)

    def test_no_skipped_middle_or_duplicate_ending(self):
        from zeno.speech_stream import EarlySpeech
        expected = "Here is the beginning. OK. Here is the ending."
        stream = EarlySpeech(object(), "hello")
        with patch("zeno.ears._speak_reply") as say:
            stream.feed(expected + " ")
            stream.finish(expected, wait=True)
            self.assertEqual(" ".join(x.args[1] for x in say.call_args_list), expected)

    def test_one_decode_per_sentence(self):
        import sys
        from zeno import voice

        async def chunks():
            for _ in range(4):
                yield {"type": "audio", "data": b"x" * 18000}

        edge, audio = MagicMock(), MagicMock()
        edge.Communicate.return_value.stream.side_effect = chunks
        audio.decode.return_value.samples = b"x" * 50000
        paths = []
        with patch.dict(sys.modules, {"edge_tts": edge, "miniaudio": audio}), patch.object(
            voice, "voice_is_local", return_value=False
        ), patch.object(voice, "warp_samples", side_effect=lambda a, *args: a):
            voice._edge_stream_emit("A complete phrase.", {}, paths.append)
        for path in paths:
            self.addCleanup(path.unlink, missing_ok=True)
        self.assertEqual(len(paths), 1)
        self.assertEqual(len(audio.decode.call_args.args[0]), 72000)
        audio.decode.assert_called_once()
