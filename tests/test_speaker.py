import threading
import queue
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch
from zeno import speaker, ears, config

try:
    import numpy as np
except ImportError:
    np = None


@unittest.skipUnless(np is not None, "optional companion audio dependencies")
class LocalAudio(unittest.TestCase):
    def test_similar_wake_requires_a_real_leading_wake_in_confirmation(self):
        with patch.object(ears, "_faster_whisper_transcribe",
                          return_value={"text": "Hey zero, what time is it?"}) as transcribe:
            self.assertEqual(ears._decode_wake(bytes(32000), "hey zero", 0.8), "")
            transcribe.return_value = {"text": "Hey Zeno, what time is it?"}
            self.assertEqual(ears._decode_wake(bytes(32000), "hey zero", 0.8),
                             "Hey Zeno, what time is it?")

    def test_echo_and_double_talk(self):
        rng = np.random.default_rng(31)
        echo = speaker.Echo.__new__(speaker.Echo)
        echo.samples = rng.normal(0, 2100, 8000).astype(np.float32)
        echo.start = 0
        x = echo.samples[4200:5224] * .54
        other = rng.normal(0, 1800, len(x))
        with patch("zeno.speaker.time.monotonic", return_value=.4):
            self.assertEqual(echo.clean(x.astype("<i2").tobytes()), bytes(2048))
            mixed = (x+other).astype("<i2").tobytes()
            clean = np.frombuffer(echo.clean(mixed), "<i2")
            self.assertLess(np.std(clean-other), np.std(x)*.2)

    def test_profile_and_forget(self):
        with tempfile.TemporaryDirectory() as root, patch.object(config, "DATA_DIR", Path(root)):
            np.save(speaker.profile(), np.array([0., 1.]))
            with patch.object(speaker, "speech_sample", return_value=bytes(24000)), \
                    patch.object(speaker, "embedding", return_value=np.array([1., 0.])) as embed:
                self.assertFalse(speaker.matches(b"sample"))
                embed.assert_called_once()
            speaker.manage("forget")
            self.assertFalse(speaker.profile().exists())

    def test_interrupt_filters_echo_and_respects_mute(self):
        work = queue.Queue()
        with patch.dict(ears._wake_service, queue=work), patch.object(config, "interaction_settings", return_value={"interruptions": True}), \
                patch.object(speaker, "matches", return_value=True), patch.object(ears, "capture_is_current", return_value=True) as current, \
                patch("zeno.voice.stop_playback") as stop, patch("zeno.voice.playback_epoch", return_value=2), \
                patch.object(ears, "_faster_whisper_transcribe", return_value={"text":"Hey Zeno, hello"}):
            def run(spoken):
                self.assertTrue(ears._interrupt_busy.acquire(False))
                ears._interrupt(bytes(32000), 1, threading.Event(), spoken, 2)
            run("Hey Zeno, hello.")
            stop.assert_not_called()
            run("A different answer")
            stop.assert_called_once()
            self.assertEqual(work.get_nowait()[3], "Hey Zeno, hello")
            current.return_value = False
            run("Another reply")
            self.assertTrue(work.empty())
            stop.assert_called_once()

    def test_profile_bank_and_corrupt_profile(self):
        vector = np.array([1., 0.])
        self.assertEqual(speaker.compare(vector, vector), 1.)
        self.assertGreater(speaker.compare(vector, np.array([vector, [.8,.6]])), .9)
        for invalid in [np.zeros(2), np.ones(3), np.array([np.nan, 0.])]:
            with self.assertRaises(ValueError):
                speaker.compare(vector, invalid)

    def test_gate_preserves_context_and_rejects_loud_noise(self):
        with patch.dict("sys.modules", {"faster_whisper.vad": None}):
            gate = ears._SpeechGate()
        from unittest.mock import Mock
        gate.session = Mock()
        def run(_, data):
            return np.array([.25]), data["h"] + 1, data["c"] + 1
        gate.session.run.side_effect = run
        chunk = np.full(1024, 2000, dtype="<i2").tobytes()
        self.assertFalse(gate.voiced(chunk, .06, False))
        self.assertTrue(gate.voiced(chunk, .06, True))
        self.assertEqual(gate.h.max(), 2)
        self.assertGreater(gate.session.run.call_args.args[1]["input"][0,0], 0)
        gate.reset()
        self.assertEqual(gate.h.max(), 0)

    def test_quiet_pcm_gain_is_only_for_recognition(self):
        samples = (110 * np.sin(np.arange(3200) * .09)).astype("<i2")
        wav = samples.tobytes()
        boosted = ears._recognizer_samples(wav)
        self.assertGreater(float(np.max(np.abs(boosted))), .03)
        self.assertEqual(samples.tobytes(), wav)
        self.assertFalse(np.any(ears._recognizer_samples(bytes(6400))))

    def test_studio_wake_test_cannot_execute_or_enroll(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(config,"DATA_DIR",Path(folder)), \
                patch.object(ears,"_streaming_available",return_value=True), \
                patch.object(ears,"mic_enabled",return_value=True), \
                patch.object(ears,"_listen_mic_whisper",return_value={"pcm":bytes(32000)}), \
                patch.object(ears,"_faster_whisper_transcribe",return_value={"ok":True,"text":"Hey Zeno, open settings"}) as decoder, \
                patch.object(ears,"run_turn") as turn:
            self.assertEqual(speaker.manage("wake-test"), {"wake":True,"match":None})
            self.assertTrue(decoder.call_args.kwargs["local_only"])
            turn.assert_not_called()
            self.assertFalse(speaker.profile().exists())


    def test_short_wake_may_listen_but_cannot_dispatch_a_request(self):
        stop = threading.Event()
        with patch.dict(ears._stream_state, mode="companion", awake_until=0), \
                patch.object(ears, "capture_is_current", return_value=True), \
                patch.object(ears, "wake_detector_ready", return_value=True), \
                patch.object(ears, "_wake_prefix", return_value=("hey zee no", 1.1)), \
                patch.object(speaker, "matches", return_value=False), \
                patch.object(speaker, "match_outcome", return_value="too_short"), \
                patch.object(ears, "_decode_wake", return_value="Hey Zeno") as decode, \
                patch.object(ears, "_handle_utterance") as handle:
            ears._transcribe_segment(None, bytes(24000), 1.0, 1, stop)
            handle.assert_called_once_with(None, "Hey Zeno", 1.0)
            handle.reset_mock()
            decode.return_value = "Hey Zeno send an email"
            ears._transcribe_segment(None, bytes(24000), 1.0, 1, stop)
            handle.assert_not_called()
