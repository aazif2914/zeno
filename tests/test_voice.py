"""Voice tests: DSP warp math, profiles, brain voice commands (speak mocked)."""
import math
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from zeno import voice


def _sine(freq=220.0, sr=22050, secs=0.6):
    return [0.5 * math.sin(2 * math.pi * freq * i / sr) for i in range(int(sr * secs))]


class TestWarp(unittest.TestCase):
    def test_pitch_down_lengthens_and_lowers(self):
        sr = 22050
        x = _sine(220, sr)
        y = voice.warp_samples(x, sr, pitch=0.5, intensity=0.0)  # floored to 0.75
        self.assertGreater(len(y), int(len(x) * 1.25))
        self.assertAlmostEqual(voice.estimate_pitch_hz(y, sr), 165, delta=25)

    def test_intensity_zero_is_dry_pitch_shift_only(self):
        sr = 22050
        x = _sine(220, sr)
        y = voice.warp_samples(x, sr, pitch=1.0, intensity=0.0)
        self.assertEqual(len(y), len(x))
        self.assertAlmostEqual(voice.estimate_pitch_hz(y, sr), 220, delta=25)

    def test_wet_warp_normalizes_and_stays_finite(self):
        sr = 22050
        y = voice.warp_samples(_sine(180, sr), sr, pitch=0.85, intensity=0.8)
        self.assertTrue(all(math.isfinite(v) for v in y))
        self.assertLessEqual(max(abs(v) for v in y), 0.9)

    def test_wav_roundtrip(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            p = Path(td) / "a.wav"
            voice.write_wav_mono(p, _sine(200), 22050)
            samples, sr = voice.read_wav_mono(p)
            self.assertEqual(sr, 22050)
            self.assertGreater(len(samples), 10000)


class TestProfiles(unittest.TestCase):
    def test_three_distinct_profiles(self):
        profs = voice.load_profiles()
        self.assertEqual(set(profs), {"zeno_oliver", "zeno", "zeno_emily"})
        self.assertEqual(len({p["edge_voice"] for p in profs.values()}), 3)
        for p in profs.values():
            self.assertEqual((p["pitch"], p["intensity"]), (1.0, 0.0))

    def test_unknown_profile_falls_back(self):
        name, prof = voice.get_profile("does_not_exist")
        self.assertEqual(name, "zeno")
        self.assertIn("pitch", prof)

    def test_legacy_selections_migrate(self):
        for old, expected in [
            ("zeno_whisper", "zeno_oliver"), ("zeno_villain", "zeno_oliver"),
            ("zeno_natural", "zeno"), ("zeno_offline", "zeno"),
            ("oliver", "zeno_oliver"), ("emily", "zeno_emily"),
        ]:
            self.assertEqual(voice.get_profile(old)[0], expected)

    def test_old_override_file_cannot_restore_duplicate_voices(self):
        with tempfile.TemporaryDirectory() as td:
            import json
            folder = Path(td)
            (folder / "voices.json").write_text(json.dumps({
                "zeno_whisper": {"edge_voice": "wrong"},
                "zeno_emily": {"edge_voice": "wrong"},
            }))
            with mock.patch.object(voice, "CONFIG_DIR", folder):
                profiles = voice.load_profiles()
            self.assertEqual(len(profiles), 3)
            self.assertEqual(profiles["zeno_emily"]["edge_voice"], "en-IE-EmilyNeural")

    def test_emotion_rates_combine_with_profile_rate(self):
        _, profile = voice.get_profile("zeno")
        for delivery, expected in {"natural":"", "excited":"+6%", "gentle":"-10%"}.items():
            token = voice.spoken_delivery.set(delivery)
            try:
                self.assertEqual(voice.combined_edge_rate(profile), expected)
            finally:
                voice.spoken_delivery.reset(token)

    def test_character_fallbacks_do_not_reuse_default_engine(self):
        for name in ("oliver", "emily"):
            _, profile = voice.get_profile(name)
            self.assertEqual([engine for engine, _ in voice._ordered_engines(profile)],
                             ["edge-neural", "windows-sapi"])

    def test_engine_preference_order(self):
        order = [name for name, _ in voice._ordered_engines({"engine": "piper"})]
        self.assertEqual(order[0], "piper")
        order2 = [name for name, _ in voice._ordered_engines({"engine": "sapi"})]
        self.assertEqual(order2[0], "windows-sapi")

    def test_pitch_floor_clamp(self):
        sr = 22050
        x = _sine(220, sr, 0.4)
        y = voice.warp_samples(x, sr, pitch=0.4, intensity=0.0)  # below floor
        # floored at 0.75 -> length ~1.33x, NOT 2.5x
        self.assertLess(len(y), int(len(x) * 1.6))


class TestBrainVoiceCommands(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        from zeno.brain import Brain
        from zeno.memory import Memory
        self.brain = Brain(Memory(Path(self.tmp.name) / "v.db"))

    def tearDown(self):
        self.brain.memory.close()
        self.tmp.cleanup()

    def test_voice_on_off_list(self):
        import zeno.config as cfg

        with mock.patch.object(cfg, "CONFIG_DIR", Path(self.tmp.name)):
            self.assertIn("Voice on", self.brain.handle("voice on"))
            self.assertTrue(self.brain.voice_on)
            out = self.brain.handle("voice list")
            self.assertIn("zeno_emily", out)
            self.assertIn("Voice off", self.brain.handle("voice off"))
        self.assertFalse(self.brain.voice_on)

    def test_voice_say_uses_engine(self):
        fake = {"ok": True, "engine": "windows-sapi", "profile": "zeno_prime",
                "wav": "x.wav", "seconds": 1.0}
        with mock.patch("zeno.voice.speak", return_value=fake) as sp:
            out = self.brain.handle("voice say All systems green, Boss.")
        self.assertIn("Spoken", out)
        sp.assert_called_once()

    def test_voice_set_unknown(self):
        out = self.brain.handle("voice set nope_profile")
        self.assertIn("Unknown profile", out)

    def test_chat_answers_general_questions_without_sources(self):
        with mock.patch("zeno.brain.call_brain",
                        return_value={"content": "Paris is the capital of France."}) as cb:
            out = self.brain.chat("What is the capital of France?")
        self.assertIn("Paris", out)
        self.assertNotIn("SOURCES", cb.call_args[0][0])

    def test_chat_personal_question_abstains_when_source_missing(self):
        self.brain.memory.remember("The supplier is Acme GmbH.", source="boss")
        with mock.patch("zeno.brain.call_brain",
                        return_value={"content": "I don't have a source for that yet, Boss."}) as cb:
            out = self.brain.chat("Who is my supplier and what is their phone number?")
        self.assertIn("SOURCES", cb.call_args[0][0])
        self.assertIn("don't have a source", out)

    def test_open_youtube_search_runs_instantly(self):
        with mock.patch("webbrowser.open", return_value=True) as op:
            out = self.brain.handle("open youtube search cats and dogs")
        op.assert_called_once()
        url = op.call_args[0][0]
        self.assertIn("youtube.com/results", url)
        self.assertIn("cats+and+dogs", url)
        self.assertIn("Opening YouTube search", out)

    def test_search_on_site_google_and_homepage(self):
        with mock.patch("webbrowser.open", return_value=True) as op:
            self.brain.handle("play lofi beats on youtube")
            self.assertIn("lofi+beats", op.call_args[0][0])
            self.brain.handle("search best headphones")
            self.assertIn("google.com/search", op.call_args[0][0])
            out = self.brain.handle("open youtube")
        self.assertEqual(op.call_args[0][0], "https://www.youtube.com")
        self.assertIn("Opening YouTube", out)

    def test_what_am_i_doing_uses_recent_screen(self):
        with mock.patch("zeno.brain.recent_screen_text",
                        return_value="You are editing a document."), \
             mock.patch("zeno.brain.active_window_title",
                        return_value="notes.txt — Notepad"):
            out = self.brain.handle("what am i doing")
        self.assertIn("Notepad", out)
        self.assertIn("editing a document", out)

    def test_screen_watch_status_command(self):
        out = self.brain.handle("screen watch status")
        self.assertIn("Screen watch is", out)
        self.assertIn("Local OCR:", out)

    def test_clean_for_speech_strips_markdown_and_symbols(self):
        out = voice.clean_for_speech(
            "**Media & generation**\n- Generate images, see https://example.com/x,, fast - now\n# Heading")
        self.assertNotIn("*", out)
        self.assertNotIn("http", out)
        self.assertNotIn(",,", out)
        self.assertTrue(out.startswith("Media and generation"))
        self.assertIn("Heading", out)

    def test_spoken_status_drops_repeated_title_and_separates_items(self):
        text = "Store update, Boss:\n- Two orders are open\n- One item is low in stock"
        self.assertEqual(voice.clean_for_speech(text),
                         "Store update. Two orders are open. One item is low in stock")
        self.assertEqual(voice.clean_for_speech("Ask your boss about it."), "Ask your boss about it.")

    def test_speak_cleans_text_before_synthesis(self):
        captured = {}

        def fake_synth(text, profile_name=None):
            captured["text"] = text
            return {"ok": True, "engine": "fake", "profile": "x", "wav": "", "seconds": 1}

        with mock.patch.object(voice, "synthesize", side_effect=fake_synth):
            voice.speak("**Orders** - 3 pending,, Boss — see https://shop.example.com/orders", play=False)
        self.assertNotIn("*", captured["text"])
        self.assertNotIn("http", captured["text"])
        self.assertNotIn(",,", captured["text"])

    def test_greetings_and_leading_wake_word(self):
        import zeno.config as cfg
        from zeno import emotion

        with mock.patch.object(cfg, "CONFIG_DIR", Path(self.tmp.name)), \
                mock.patch.object(emotion, "_STATE_PATH", Path(self.tmp.name) / "emotion.json"):
            greeting = self.brain.handle("hey")
            self.assertTrue(greeting)
            self.assertTrue("here" in greeting or "listening" in greeting)
            self.assertIn("here", self.brain.handle("Hey Zeno"))
            self.assertIn("Anytime", self.brain.handle("thanks"))
            out = self.brain.handle("hey zeno voice off")
            self.assertIn("Voice off", out)
            self.assertFalse(self.brain.voice_on)

    def test_greeting_keeps_due_notice_and_acknowledges_wake(self):
        from zeno import initiative
        with mock.patch.object(initiative,"suggestion", return_value={"text":"One reminder is due."}):
            response = initiative.greeting(self.brain.memory)
        self.assertIn("here",response)
        self.assertIn("One reminder is due.",response)


class TestVoiceSetup(unittest.TestCase):
    def test_picker_chooses_and_saves(self):
        from zeno import voice_setup
        chosen = voice_setup.CANDIDATES[2]  # sapi = instant, no install needed
        with mock.patch.object(voice_setup, "install_candidate", return_value=True), \
             mock.patch.object(voice_setup, "_preview", return_value={"ok": True}), \
             mock.patch.object(voice_setup, "set_default_profile", return_value=True) as save:
            inputs = iter(["3"])
            result = voice_setup.run_setup(input_fn=lambda prompt="": next(inputs),
                                             out=lambda *a: None)
        self.assertEqual(result, "zeno_emily")
        save.assert_called_once_with("zeno_emily")

    def test_picker_default_is_villain(self):
        from zeno import voice_setup
        with mock.patch.object(voice_setup, "install_candidate", return_value=True), \
             mock.patch.object(voice_setup, "_preview", return_value={"ok": True}), \
             mock.patch.object(voice_setup, "set_default_profile", return_value=True):
            inputs = iter([""])
            result = voice_setup.run_setup(input_fn=lambda prompt="": next(inputs),
                                             out=lambda *a: None, preview=False)
        self.assertEqual(result, "zeno_oliver")

    def test_piper_model_url_is_upstream(self):
        from zeno import voice_setup
        self.assertIn("huggingface.co/rhasspy/piper-voices", voice_setup.PIPER_ONNX_URL)


if __name__ == "__main__":
    unittest.main()
