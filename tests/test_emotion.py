"""Emotion system: cues, misname escalation, instant local reactions,
voice cache, and sentence-streamed early speech."""
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from zeno import emotion, voice
from zeno.emotion import (decay_state, default_state, emotion_for,
                          misname_for, record_misname, record_positive)
from zeno.initiative import emotional_reply
from zeno.persona import SYSTEM_PROMPT, delivery_for, emotion_instruction


class EmotionCueTests(unittest.TestCase):
    def test_full_emotion_range_from_clear_cues(self):
        cases = {
            "I got the job!": "excited",
            "I finally finished it": "excited",
            "I'm so proud, I did it": "proud",
            "I'm overwhelmed": "gentle",
            "I'm scared and anxious": "gentle",
            "I'm worried about the results": "worried",
            "I'm so tired": "sleepy",
            "I'm bored": "playful",
            "Just kidding, haha": "playful",
            "Thank you so much": "grateful",
            "Sorry, forgive me": "relieved",
            "You never listen to me": "hurt",
            "Can you check something?": "natural",
        }
        for text, expected in cases.items():
            self.assertEqual(emotion_for(text), expected, text)

    def test_reply_cues(self):
        self.assertEqual(emotion_for("okay", "Congratulations, you did it!"), "proud")
        self.assertEqual(emotion_for("okay", "I'm sorry to hear that."), "gentle")

    def test_honorific_name_is_trimmed_to_the_honorific(self):
        from zeno.persona import companion_detail

        self.assertEqual(companion_detail("call me sir always and be friendly"), ("name", "sir"))
        self.assertEqual(companion_detail("My name is Mira"), ("name", "Mira"))

    def test_legacy_delivery_labels_still_work(self):
        self.assertEqual(delivery_for("I got the job!"), "bright")
        self.assertEqual(delivery_for("I'm overwhelmed."), "gentle")
        self.assertEqual(delivery_for("Can you check something?"), "natural")

    def test_persona_prompt_keeps_even_tense_replies_polite(self):
        # OpenJarvis/Zoey-style core: helpful, creative, conversational,
        # polite — emotional, never rude (no Ultron villain manner).
        self.assertIn("helpful personal AI assistant", SYSTEM_PROMPT)
        self.assertIn("helpful, creative", SYSTEM_PROMPT)
        self.assertIn("never be rude", SYSTEM_PROMPT.lower())
        self.assertIn("threatening", SYSTEM_PROMPT.lower())
        self.assertNotIn("address the user as 'sir'", SYSTEM_PROMPT.lower())
        self.assertIn("polite", emotion_instruction("annoyed"))
        self.assertIn("focus on what they need", emotion_instruction("possessive"))
        self.assertEqual(emotion_instruction("natural"), "")

    def test_state_mood_colours_a_plain_turn(self):
        state = record_misname(default_state(1_000), "xeno", now=1_000)
        self.assertEqual(emotion_for("hi", state=state, now=1_100), "annoyed")
        state = record_misname(state, "zeeno", now=1_200)
        self.assertEqual(emotion_for("hey zeeno", state=state, now=1_300), "possessive")
        # Bright moods do not bleed into the next unrelated command.
        bright = decay_state(state, now=1_300)
        bright["mood"] = "excited"
        self.assertEqual(emotion_for("voice off", state=bright, now=1_300), "natural")


class MisnameTests(unittest.TestCase):
    def test_vocative_misnames_are_caught(self):
        for text in ("Hey Xeno", "xeno, open youtube", "Hey Zeeno",
                     "okay Zino, hi", "Hello Zenno."):
            self.assertIsNotNone(misname_for(text), text)

    def test_other_ai_vocative_is_possessive_trigger(self):
        self.assertEqual(misname_for("Hey Alexa, play music"), ("alexa", "other-ai"))
        self.assertEqual(emotion_for("Hey Alexa"), "possessive")

    def test_no_false_positives_for_correct_or_third_person(self):
        self.assertIsNone(misname_for("Hey Zeno, open youtube"))
        self.assertIsNone(misname_for("Tell me about Xeno the philosopher"))
        self.assertIsNone(misname_for("I use ChatGPT for coding"))
        self.assertIsNone(misname_for("Hey Aurelius, status"))
        self.assertIsNone(misname_for(""))

    def test_escalation_decay_and_forgiveness(self):
        state = record_misname(default_state(1_000), "xeno", now=1_000)
        self.assertEqual((state["misname_count"], state["mood"]), (1, "annoyed"))
        state = record_misname(state, "zeeno", now=1_300)
        self.assertEqual((state["misname_count"], state["mood"]), (2, "possessive"))
        state = record_misname(state, "zeeno", now=1_400)
        self.assertEqual(state["intensity"], 3)
        # Correct name softens one rung; apology clears it.
        softened = record_positive(state, "correct-name", now=1_500)
        self.assertEqual(softened["misname_count"], 2)
        forgiven = record_positive(state, "apology", now=1_500)
        self.assertEqual(forgiven["misname_count"], 0)
        self.assertEqual(forgiven["mood"], "relieved")
        # A fresh window restarts the count, and idle moods decay away.
        fresh = record_misname(state, "xeno", now=1_400 + 601)
        self.assertEqual(fresh["misname_count"], 1)
        decayed = decay_state(state, now=1_400 + 1801)
        self.assertEqual(decayed["mood"], "natural")
        self.assertEqual(decayed["misname_count"], 0)


class InstantReactionTests(unittest.TestCase):
    def test_pure_misname_escalates_and_apology_forgives(self):
        first = emotional_reply("Hey Xeno", state=default_state(2_000), now=2_000)
        self.assertIsNotNone(first)
        line, mood, state = first
        self.assertIn("Zeno", line)
        self.assertEqual(mood, "annoyed")
        line2, mood2, state2 = emotional_reply("Zeeno?", state=state, now=2_100)
        self.assertEqual(mood2, "possessive")
        self.assertIn("Zeno", line2)
        forgiven = emotional_reply("Sorry Zeno", state=state2, now=2_200)
        self.assertIsNotNone(forgiven)
        self.assertEqual(forgiven[1], "relieved")
        self.assertEqual(forgiven[2]["misname_count"], 0)

    def test_misname_before_a_directive_is_not_swallowed(self):
        self.assertIsNone(emotional_reply(
            "Hey Xeno, open youtube", state=default_state(3_000), now=3_000))

    def test_pure_emotional_moments(self):
        cases = {
            "thanks": "grateful",
            "I'm tired": "sleepy",
            "I'm sad": "gentle",
            "I'm bored": "playful",
            "I got the job!": "excited",
        }
        for text, expected in cases.items():
            result = emotional_reply(text, state=default_state(4_000), now=4_000)
            self.assertIsNotNone(result, text)
            self.assertEqual(result[1], expected, text)
            self.assertTrue(result[0])
        goodbye = emotional_reply("bye", state=default_state(4_000), now=4_000)
        self.assertIn(goodbye[1], ("possessive", "sleepy"))

    def test_name_corrected_then_how_are_you_is_relieved_and_local(self):
        annoyed = record_misname(default_state(6_000), "xeno", now=6_000)
        result = emotional_reply("It's Zeno. How are you?", state=annoyed, now=6_100)
        self.assertIsNotNone(result)
        line, mood, state = result
        self.assertEqual(mood, "relieved")
        self.assertEqual(state["misname_count"], 0)
        self.assertIn("doing well", line)
        self.assertNotIn("[S", line)

    def test_how_are_you_and_introductions_are_instant_and_warm(self):
        how = emotional_reply("How are you?", state=default_state(7_000), now=7_000)
        self.assertIsNotNone(how)
        self.assertIn("?", how[0])  # asks back, in character
        intro = emotional_reply("Introduce yourself", state=default_state(7_000), now=7_000)
        self.assertIsNotNone(intro)
        self.assertIn("Zeno", intro[0])
        # Still sulky when the name was just mangled.
        annoyed = record_misname(default_state(7_000), "xeno", now=7_000)
        sulky = emotional_reply("How are you?", state=annoyed, now=7_100)
        self.assertEqual(sulky[1], "annoyed")
        self.assertIn("Zeno", sulky[0])
        self.assertNotIn("Rude", sulky[0])

    def test_spoken_text_never_reads_citations_aloud(self):
        spoken = voice.clean_for_speech("I am doing well, sir [S1]. See [S1, S2] there.")
        self.assertNotIn("S1", spoken)
        self.assertNotIn("[", spoken)

    def test_substantive_messages_fall_through_to_chat(self):
        self.assertIsNone(emotional_reply(
            "I got the job and I start on Monday, what should I wear?",
            state=default_state(5_000), now=5_000))
        self.assertIsNone(emotional_reply(
            "What is the capital of France?", state=default_state(5_000), now=5_000))


class BrainEmotionIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        from zeno.brain import Brain
        from zeno.memory import Memory

        self.state_path = Path(self.tmp.name) / "emotion.json"
        patcher = mock.patch.object(emotion, "_STATE_PATH", self.state_path)
        patcher.start()
        self.addCleanup(patcher.stop)
        # "voice off" commands must never touch the real config.
        from zeno import config

        cfg_patcher = mock.patch.object(config, "CONFIG_DIR", Path(self.tmp.name) / "config")
        cfg_patcher.start()
        self.addCleanup(cfg_patcher.stop)
        self.brain = Brain(Memory(Path(self.tmp.name) / "e.db"))
        self.addCleanup(self.brain.memory.close)

    def test_pure_misname_is_corrected_locally(self):
        out = self.brain.handle("hey xeno")
        self.assertIn("Zeno", out)
        self.assertEqual(self.brain._load_emotion_state()["misname_count"], 1)

    def test_misname_directive_gets_correction_prefix_and_still_runs(self):
        with mock.patch("webbrowser.open", return_value=True):
            out = self.brain.handle("hey xeno open youtube")
        self.assertIn("Zeno", out)
        self.assertIn("Opening YouTube", out)

    def test_how_are_you_needs_no_ai_and_carries_no_citation(self):
        with mock.patch("zeno.brain.call_brain", side_effect=AssertionError("AI called")):
            out = self.brain.handle("It's Zeno. How are you?")
        self.assertIn("doing well", out)
        self.assertNotIn("[S", out)

    def test_editable_soul_persona_reaches_chat_without_rebuild(self):
        from zeno import config
        from zeno.persona import load_system_prompt

        soul = Path(self.tmp.name) / "config" / "persona.md"
        soul.parent.mkdir(parents=True, exist_ok=True)
        soul.write_text("CUSTOM SOUL: be kind and brief.", encoding="utf-8")
        self.assertEqual(load_system_prompt(), "CUSTOM SOUL: be kind and brief.")
        with mock.patch("zeno.brain.call_brain", return_value={"content": "Hello."}) as cb:
            self.brain.chat("hello there")
        self.assertEqual(cb.call_args.kwargs.get("system"), "CUSTOM SOUL: be kind and brief.")

    def test_correct_name_after_misname_softens(self):
        self.brain.handle("hey xeno")
        self.brain.handle("hey zeno voice off")
        self.assertEqual(self.brain._load_emotion_state()["misname_count"], 0)


class GreetingContextTests(unittest.TestCase):
    def test_repeated_hi_gets_a_short_acknowledgment(self):
        from zeno.initiative import greeting
        from zeno.memory import Memory

        with tempfile.TemporaryDirectory() as folder:
            memory = Memory(Path(folder) / "g.db")
            try:
                memory.save_turn("hi", "Good morning. I'm here.", "voice")
                state = default_state(time.time())
                out = greeting(memory, state, now=time.time())
                self.assertIn("here", out)
                self.assertNotIn("Already said hi", out)
            finally:
                memory.close()


class SpeedPathTests(unittest.TestCase):
    def test_hidden_subprocess_kwargs_only_on_windows(self):
        from zeno import config

        with mock.patch.object(config.sys, "platform", "win32"):
            self.assertEqual(config.hidden_subprocess_kwargs(), {"creationflags": 0x08000000})
        with mock.patch.object(config.sys, "platform", "linux"):
            self.assertEqual(config.hidden_subprocess_kwargs(), {})

    @unittest.skipUnless(__import__("sys").platform == "win32", "window flash is Windows-only")
    def test_sapi_synth_hides_its_powershell_window(self):
        captured = {}

        def fake_run(args, **kwargs):
            captured.update(kwargs)
            out = Path(args[args.index("-OutFile") + 1])
            out.write_bytes(b"x" * 2000)
            return mock.Mock(returncode=0)

        with tempfile.TemporaryDirectory() as folder:
            with mock.patch.object(voice._SAPI_WORKER, "synth", return_value=False), \
                    mock.patch("zeno.voice.subprocess.run", side_effect=fake_run):
                ok = voice._synth_sapi("hello", {"rate": 0, "sapi_voice": ""}, Path(folder) / "o.wav")
        self.assertTrue(ok)
        self.assertEqual(captured.get("creationflags"), 0x08000000)

    @unittest.skipUnless(__import__("sys").platform == "win32", "window flash is Windows-only")
    def test_sapi_worker_is_persistent_and_hidden(self):
        import io

        captured = {}

        class FakeProc:
            def __init__(self):
                self.stdin = io.StringIO()
                self.stdout = io.StringIO("OK\nOK\n")
            def poll(self):
                return None
            def kill(self):
                pass

        def fake_popen(args, **kwargs):
            captured.update(kwargs)
            return FakeProc()

        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "o.wav"
            out.write_bytes(b"x" * 2000)
            worker = voice._SapiWorker()
            with mock.patch("zeno.voice.subprocess.Popen", side_effect=fake_popen):
                self.assertTrue(worker.synth("hello", {"sapi_voice": "V"}, out, 0, "normal"))
                self.assertTrue(worker.synth("again", {"sapi_voice": "V"}, out, 1, "lower"))
        self.assertEqual(captured.get("creationflags"), 0x08000000)

    def test_speak_reply_speaks_sentence_by_sentence(self):
        from zeno import ears

        synthesized, played = [], []

        def fake_stream(text, profile_name=None, emit=None):
            synthesized.append(text)
            emit(Path("fake-segment.wav"))
            return 1

        def fake_play(path):
            played.append(Path(path).name)
            return True

        brain = mock.Mock()
        brain.voice_profile = None
        with mock.patch.object(ears, "_should_speak", return_value=True), \
                mock.patch("zeno.voice.synthesize_stream", side_effect=fake_stream), \
                mock.patch("zeno.voice.play_wav", side_effect=fake_play):
            ears._speak_reply(brain, "First sentence here. Second one follows! Third short?", "natural")
        self.assertEqual(synthesized, ["First sentence here.", "Second one follows!", "Third short?"])
        self.assertEqual(len(played), 3)

    def test_synthesize_stream_falls_back_when_no_edge(self):
        emitted = []
        with mock.patch.object(voice, "kokoro_ready", return_value=False), \
                mock.patch.object(voice, "_has_edge_tts", return_value=False), \
                mock.patch.object(voice, "synthesize",
                                  return_value={"ok": True, "wav": "x"}) as synth:
            count = voice.synthesize_stream("Hello there, this is a test.", "zeno_whisper", emitted.append)
        self.assertEqual(count, 1)
        self.assertEqual(len(emitted), 1)
        synth.assert_called_once()
        Path(emitted[0]).unlink(missing_ok=True)

    def test_synthesize_stream_emits_edge_segments(self):
        emitted = []

        def fake_edge(text, profile, emit):
            emit(Path("seg1.wav"))
            emit(Path("seg2.wav"))

        with mock.patch.object(voice, "kokoro_ready", return_value=False), \
                mock.patch.object(voice, "_has_edge_tts", return_value=True), \
                mock.patch.object(voice, "_has_miniaudio", return_value=True), \
                mock.patch.object(voice, "_edge_stream_emit", side_effect=fake_edge), \
                mock.patch.object(voice, "synthesize") as synth:
            count = voice.synthesize_stream("Streaming test sentence here.", "zeno_whisper", emitted.append)
        self.assertEqual(count, 2)
        synth.assert_not_called()

    def test_bundle_check_catches_missing_engines(self):
        import importlib.util

        script = Path(__file__).resolve().parent.parent / "scripts" / "check_bundle.py"
        spec = importlib.util.spec_from_file_location("check_bundle", script)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "Zeno.exe").touch()
            internal = root / "_internal"
            internal.mkdir()
            for name in ("edge_tts", "aiohttp", "numpy", "zeno"):
                (internal / name).mkdir()
            (internal / "_miniaudio.pyd").touch()
            (internal / "config").mkdir()
            (internal / "config" / "persona.md").touch()
            (internal / "zeno" / "sapi_worker.ps1").touch()
            (internal / "zeno" / "sapi_synth.ps1").touch()
            self.assertEqual(module.check_bundle(root), [])
            (internal / "edge_tts").rmdir()
            self.assertIn("_internal/edge_tts missing", module.check_bundle(root))

    def test_frozen_spec_bundles_edge_tts(self):
        spec = Path(__file__).resolve().parent.parent / "Zeno.spec"
        text = spec.read_text(encoding="utf-8")
        self.assertIn('collect_all("edge_tts")', text)


class VoiceCacheTests(unittest.TestCase):
    def test_short_lines_are_cached_by_profile_and_delivery(self):
        with tempfile.TemporaryDirectory() as folder:
            calls = []

            def fake_engine(text, profile, out):
                calls.append(text)
                voice.write_wav_mono(Path(out), [0.1] * 2205, 22050)
                return True

            with mock.patch.object(voice, "DATA_DIR", Path(folder)), \
                    mock.patch.object(voice, "kokoro_ready", return_value=False), \
                    mock.patch.object(voice, "_ordered_engines",
                                      return_value=[("fake", fake_engine)]):
                first = voice.synthesize("I'm here, what's on your mind?", "zeno_whisper")
                second = voice.synthesize("I'm here, what's on your mind?", "zeno_whisper")
                self.assertTrue(first["ok"])
                self.assertEqual(second["engine"], "cache")
                self.assertEqual(len(calls), 1)
                token = voice.spoken_delivery.set("annoyed")
                try:
                    third = voice.synthesize("I'm here, what's on your mind?", "zeno_whisper")
                finally:
                    voice.spoken_delivery.reset(token)
                self.assertTrue(third["ok"])
                self.assertEqual(len(calls), 2)


class EarlySpeechStreamTests(unittest.TestCase):
    def test_every_streamed_sentence_is_spoken_in_order(self):
        from zeno.speech_stream import EarlySpeech

        spoken = []
        stream = EarlySpeech(object(), "hello there")
        with mock.patch("zeno.ears._speak_reply",
                        side_effect=lambda brain, text, delivery: spoken.append(text)):
            stream.feed("Hello there friend. ")
            stream.feed("Second sentence here. Third part is pen")
            stream.feed("ding now.")
            finished = stream.finish(
                "Hello there friend. Second sentence here. Third part is pending now.",
                wait=True)
        self.assertTrue(finished)
        self.assertEqual(spoken, [
            "Hello there friend.",
            "Second sentence here.",
            "Third part is pending now.",
        ])

    def test_no_stream_means_caller_speaks_the_full_reply(self):
        from zeno.speech_stream import EarlySpeech

        stream = EarlySpeech(object(), "hello there")
        self.assertFalse(stream.finish("A complete reply.", wait=True))


if __name__ == "__main__":
    unittest.main()
