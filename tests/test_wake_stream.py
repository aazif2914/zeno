"""Streaming wake-word: fake sounddevice drives the real VAD callback."""
import importlib
import json
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.request import urlopen

from zeno import ears
from zeno.dashboard import serve_async
from zeno.memory import Memory


class _FakeStream:
    instances = []

    def __init__(self, **kwargs):
        self.callback = kwargs.get("callback")
        _FakeStream.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class StreamingWakeTests(unittest.TestCase):
    def setUp(self):
        from zeno import config

        # Import native NumPy before temporarily patching sys.modules. Its
        # extension cannot be re-imported after the patch removes its entries.
        if importlib.util.find_spec("numpy"):
            importlib.import_module("numpy")
        temporary = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temporary.cleanup)
        self.enterContext(patch.object(config, "CONFIG_DIR", Path(temporary.name)))
        _FakeStream.instances = []
        self.fake_sd = types.ModuleType("sounddevice")
        self.fake_sd.InputStream = _FakeStream
        # Constant DC blocks exercise the fallback, not speech classification.
        self.enterContext(patch.dict(sys.modules, {"faster_whisper.vad": None}))
        self.brain = Mock()
        self.brain.handle.return_value = "done"
        self.brain._speaking = False

    def tearDown(self):
        ears.stop_wake_service()

    @unittest.skipUnless(__import__("importlib.util", fromlist=["find_spec"]).find_spec("numpy"),
                         "numpy not installed (optional streaming dependency)")
    def test_streaming_vad_segment_reaches_brain_on_wake_word(self):
        import numpy as np
        with patch.dict(sys.modules, {"sounddevice": self.fake_sd}), \
             patch.object(ears, "_streaming_available", return_value=True), \
             patch.object(ears, "transcribe_file",
                          return_value={"ok": True, "text": "hey zeno briefing"}) as transcribe:
            r = ears.start_wake_service(self.brain)
            self.assertTrue(r["ok"])
            self.assertIn("streaming", r["detail"])
            for _ in range(50):
                if _FakeStream.instances:
                    break
                time.sleep(0.05)
            self.assertTrue(_FakeStream.instances)
            cb = _FakeStream.instances[0].callback
            self.assertIsNotNone(cb)
            speech = np.full((ears._STREAM_BLOCK, 1), 8000, dtype=np.int16)
            silence = np.zeros((ears._STREAM_BLOCK, 1), dtype=np.int16)
            for _ in range(20):
                cb(speech, ears._STREAM_BLOCK, None, None)
            for _ in range(25):
                cb(silence, ears._STREAM_BLOCK, None, None)
            for _ in range(60):
                # The wake counter advances before the worker dispatches the
                # directive. Wait for the event this assertion actually tests.
                if self.brain.handle.called:
                    break
                time.sleep(0.05)
        transcribe.assert_called()
        self.brain.handle.assert_called_once_with("briefing")
        status = ears.streaming_status()
        self.assertEqual(status["heard"], 1)
        self.assertGreaterEqual(status["segments"], 1)
        self.assertEqual(status["last_command"], "briefing")
        self.assertTrue(status["awake"])

    @unittest.skipUnless(__import__("importlib.util", fromlist=["find_spec"]).find_spec("numpy"),
                         "numpy optional")
    def test_failed_input_does_not_report_listening(self):
        self.fake_sd.InputStream = Mock(side_effect=RuntimeError("device unavailable"))
        with patch.dict(sys.modules, {"sounddevice": self.fake_sd}), \
             patch.object(ears, "_streaming_available", return_value=True):
            result = ears.start_wake_service(self.brain)
        self.assertFalse(result["ok"])
        self.assertIn("device unavailable", result["detail"])

    @unittest.skipUnless(importlib.util.find_spec("numpy"), "numpy optional")
    def test_disconnected_active_microphone_leaves_listening_state(self):
        class DisconnectableStream(_FakeStream):
            active = True

        self.fake_sd.InputStream = DisconnectableStream
        with patch.dict(sys.modules, {"sounddevice": self.fake_sd}), \
             patch.object(ears, "_streaming_available", return_value=True):
            self.assertTrue(ears.start_wake_service(self.brain)["ok"])
            self.assertTrue(ears.streaming_status()["active"])
            DisconnectableStream.instances[0].active = False
            ears._wake_service["thread"].join(2)
            status = ears.streaming_status()
        self.assertFalse(status["active"])
        self.assertIn("disconnected", status["error"].lower())
        self.brain.handle.assert_not_called()

    def test_wake_word_handles_whisper_mishears(self):
        for heard in ("Hey Zeno, open the stats", "hey zano briefing",
                      "hi zino, system status", "Okay Zenoh briefing"):
            woke, directive = ears.split_wake_word(heard)
            self.assertTrue(woke, heard)
            self.assertTrue(directive, heard)
        woke, directive = ears.split_wake_word("the system is fast")
        self.assertFalse(woke)
        self.assertEqual(directive, "the system is fast")
        woke, directive = ears.split_wake_word("hey zeno")
        self.assertTrue(woke)
        self.assertEqual(directive, "")

    def test_idle_wake_requires_the_name_at_the_start(self):
        with patch.dict(ears._stream_state, awake_until=0.0, awake_deadline=0.0):
            ears._handle_utterance(self.brain, "I mentioned Zeno when we were talking.")
            self.brain.handle.assert_not_called()
            ears._handle_utterance(self.brain, "Hey, Zeno, system status")
            self.brain.handle.assert_called_once_with("system status")

    def test_companion_followup_speaks_the_reply(self):
        import zeno.config as cfg

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td, \
             patch.object(cfg, "CONFIG_DIR", Path(td)), \
             patch("zeno.voice.speak", return_value={"ok": True}) as speak:
            brain = Mock()
            brain.handle.return_value = "Done, Boss."
            brain.voice_on = True
            brain._speaking = False
            ears._stream_state.update({"awake_until": time.time() + 10, "heard": 0,
                                       "followups_left": 2,
                                       "awake_deadline": time.time() + 45,
                                       "last_command": "", "companion_turns": 0,
                                       "last_reply": "", "mode": "companion"})
            ears._handle_utterance(brain, "system status")
        brain.handle.assert_called_once_with("system status")
        speak.assert_called_once()
        self.assertEqual(ears._stream_state["last_reply"], "Done, Boss.")
        self.assertEqual(ears._stream_state["companion_turns"], 1)

    def test_companion_followup_limits_stop_background_talk(self):
        import zeno.config as cfg

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td, \
             patch.object(cfg, "CONFIG_DIR", Path(td)), \
             patch("zeno.voice.speak", return_value={"ok": True}):
            brain = Mock()
            brain.handle.return_value = "Done, Boss."
            brain.voice_on = False
            brain._speaking = False
            ears._stream_state.update({"awake_until": 0.0, "awake_deadline": 0.0,
                                       "followups_left": 0, "heard": 0,
                                       "last_command": "", "companion_turns": 0,
                                       "last_reply": "", "mode": "companion"})
            # Wake word with a directive, then 2 follow-ups run; the 3rd is ignored.
            ears._handle_utterance(brain, "hey zeno system status")
            ears._handle_utterance(brain, "briefing")
            ears._handle_utterance(brain, "memory status")
            ears._handle_utterance(brain, "some television dialogue goes on and on here")
            self.assertEqual(brain.handle.call_count, 3)
            # A filler follow-up closes the window without running the brain.
            ears._handle_utterance(brain, "hey zeno system status")
            ears._handle_utterance(brain, "hey")
            self.assertEqual(brain.handle.call_count, 4)
            self.assertEqual(ears._stream_state["last_reply"], "I’ll be here.")

    def test_standalone_wake_accepts_a_full_first_message(self):
        phrase = "I am working on a prototype and want to keep the same colors when I show it tomorrow."
        with patch.dict(ears._stream_state, awake_until=0.0, last_command=""):
            ears._handle_utterance(self.brain, "hey zeno")
            ears._handle_utterance(self.brain, phrase)
        self.brain.handle.assert_called_once_with(phrase)

    def test_slow_reply_and_transcription_leave_time_to_follow_up(self):
        brain = Mock()
        brain.handle.return_value = "Ready."
        brain.voice_on = False
        with patch.dict(ears._stream_state, awake_until=0.0, awake_deadline=0.0), \
             patch.object(ears, "_followup_seconds", return_value=12), \
             patch.object(ears, "time", Mock(wraps=time, time=Mock(side_effect=[100.0, 160.0, 179.0, 179.0]))):
            ears._handle_utterance(brain, "hey zeno system status")
            self.assertEqual(ears._stream_state["awake_until"], 172.0)
            ears._handle_utterance(brain, "What did I say about the prototype?", heard_at=168.0)
        self.assertEqual(brain.handle.call_count, 2)

    def test_listen_once_prefers_companion_asr_then_sapi(self):
        with patch.object(ears, "_asr_engine", return_value="faster-whisper-tiny.en"), \
             patch.object(ears, "_streaming_available", return_value=True), \
             patch.object(ears, "_listen_mic_whisper",
                          return_value={"ok": True, "text": "system status",
                                        "engine": "faster-whisper-tiny.en"}) as whisper, \
             patch.object(ears, "_listen_sapi", return_value={"ok": True, "text": "sapi words", "engine": "windows-sapi-reco"}) as sapi:
            res = ears.listen_once(timeout_s=5)
        whisper.assert_called_once()
        sapi.assert_not_called()
        self.assertTrue(res["ok"])
        self.assertEqual(res["text"], "system status")
        with patch.object(ears, "_asr_engine", return_value="none"), \
             patch.object(sys, "platform", "win32"), \
             patch.object(ears, "_listen_sapi", return_value={"ok": True, "text": "sapi words", "engine": "windows-sapi-reco"}) as sapi:
            res = ears.listen_once(timeout_s=5)
        sapi.assert_called_once()
        self.assertEqual(res["engine"], "windows-sapi-reco")

    def test_mic_off_discards_a_turn_already_in_capture(self):
        import threading
        from zeno import config

        started = threading.Event()
        results = []

        def capture(timeout, culture, cancelled):
            started.set()
            deadline = time.monotonic() + 3
            while not cancelled() and time.monotonic() < deadline:
                time.sleep(0.01)
            return {"ok": True, "text": "never dispatch this"}

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td, \
             patch.object(config, "CONFIG_DIR", Path(td)), \
             patch.object(ears, "_capture_turn", side_effect=capture):
            thread = threading.Thread(target=lambda: results.append(ears.listen_once()))
            thread.start()
            self.assertTrue(started.wait(2))
            ears.set_mic_enabled(False, Mock())
            thread.join(3)
            self.assertFalse(thread.is_alive())
            self.assertFalse(results[0]["ok"])
            self.assertNotIn("text", results[0])

    @unittest.skipUnless(__import__("importlib.util", fromlist=["find_spec"]).find_spec("numpy"),
                         "numpy not installed (optional streaming dependency)")
    def test_listen_mic_whisper_records_and_transcribes(self):
        import threading

        import numpy as np

        _FakeStream.instances = []

        def drive():
            for _ in range(60):
                if _FakeStream.instances:
                    break
                time.sleep(0.05)
            cb = _FakeStream.instances[0].callback
            speech = np.full((ears._STREAM_BLOCK, 1), 8000, dtype=np.int16)
            silence = np.zeros((ears._STREAM_BLOCK, 1), dtype=np.int16)
            for _ in range(15):
                cb(speech, ears._STREAM_BLOCK, None, None)
            for _ in range(25):
                cb(silence, ears._STREAM_BLOCK, None, None)

        with patch.dict(sys.modules, {"sounddevice": self.fake_sd}), \
             patch.object(ears, "_streaming_available", return_value=True), \
             patch.object(ears, "transcribe_file",
                          return_value={"ok": True, "text": "system status",
                                        "engine": "faster-whisper-tiny.en"}):
            thread = threading.Thread(target=drive)
            thread.start()
            res = ears._listen_mic_whisper(timeout_s=10)
            thread.join(timeout=5)
        self.assertTrue(res["ok"])
        self.assertEqual(res["text"], "system status")

    def test_streaming_status_and_level_endpoints(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            memory = Memory(Path(td) / "wake.db")
            brain = Mock(memory=memory)
            server = serve_async(brain, port=0)
            try:
                with urlopen(f"http://127.0.0.1:{server.server_port}/api/wake/status", timeout=5) as resp:
                    wake = json.loads(resp.read())
                with urlopen(f"http://127.0.0.1:{server.server_port}/api/mic/level", timeout=5) as resp:
                    level = json.loads(resp.read())
            finally:
                server.shutdown()
                server.server_close()
                memory.close()
        self.assertIn("streaming", wake)
        self.assertIn("level", level)
        self.assertIn("available", level)


if __name__ == "__main__":
    unittest.main()
