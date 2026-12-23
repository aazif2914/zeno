"""Offline checks for Voice Studio and speech routing."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from zeno import voice


class VoiceStudioPreferencesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = self.enterContext(TemporaryDirectory())
        self.root = Path(self.tmp)
        self.enterContext(patch.object(voice, "CONFIG_DIR", self.root))
        self.enterContext(patch.object(voice, "DATA_DIR", self.root))
        self.enterContext(patch("zeno.config.interaction_settings", return_value={}))
        self.enterContext(patch.object(voice, "kokoro_ready", return_value=False))

    def test_voice_settings_persist_and_validation_is_atomic(self):
        self.assertEqual(len(voice.kokoro_voice_catalog()), 9)
        voice.change_voice_settings(voice="bm_george", speed=0.95, private=True)
        self.assertEqual(voice.kokoro_voice_override(), "bm_george")
        self.assertEqual(voice.current_kokoro_speed(), 0.95)
        self.assertTrue(voice.voice_is_local())
        with self.assertRaises(ValueError):
            voice.change_voice_settings(voice="bf_emma", speed=True, private=False)
        self.assertEqual(voice.kokoro_voice_override(), "bm_george")
        self.assertTrue(voice.voice_is_local())
        voice.change_voice_settings(voice="", private=False)
        self.assertEqual(voice.kokoro_voice_override(), "")
        self.assertFalse(voice.voice_is_local())

    def test_private_hindi_speech_never_reaches_cloud_or_english_kokoro(self):
        voice.change_voice_settings(private=True, voice="bm_george")

        def unavailable(text, profile, path):
            self.assertEqual(profile["sapi_culture"], "hi-IN")
            return False

        with patch.dict(voice._ENGINE_FUNCS, {"sapi": ("windows-sapi", unavailable),
                                              "edge": ("edge-neural", self.fail)}), \
             patch.object(voice, "_edge_stream_emit", side_effect=AssertionError), \
             patch.object(voice, "_has_edge_tts", return_value=True):
            res = voice.synthesize(voice.HINDI_SAMPLE_LINE, out_wav=self.root/"out.wav")
            self.assertIn("No offline Hindi voice", res["detail"])
            self.assertEqual(voice.synthesize_stream(voice.HINDI_SAMPLE_LINE, emit=self.fail), 0)

    def test_online_hindi_uses_hindi_voice_in_preview_and_stream(self):
        calls = []

        def synth(text, profile, path):
            calls.append(profile["edge_voice"])
            voice.write_wav_mono(path, [0.03] * 1000, voice.TARGET_SR)
            return True

        def stream(text, profile, emit):
            calls.append(profile["edge_voice"])
            emit(self.root/"stream.wav")

        with patch.dict(voice._ENGINE_FUNCS, {"edge": ("edge-neural", synth)}), \
             patch.object(voice, "_edge_stream_emit", side_effect=stream), \
             patch.object(voice, "_has_edge_tts", return_value=True), \
             patch.object(voice, "_has_miniaudio", return_value=True):
            self.assertTrue(voice.synthesize(voice.HINDI_SAMPLE_LINE, out_wav=self.root/"out.wav")["ok"])
            self.assertEqual(voice.synthesize_stream(voice.HINDI_SAMPLE_LINE, emit=lambda path: None), 1)
        self.assertEqual(calls, ["hi-IN-MadhurNeural", "hi-IN-MadhurNeural"])

    def test_global_offline_mode_also_disables_remote_speech(self):
        with patch("zeno.config.interaction_settings", return_value={"local_only":True}):
            self.assertTrue(voice.voice_is_local())

