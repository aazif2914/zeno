"""Milestone C: offline voice continuity, echo/halt safety, Tamil clock, and latency checks."""
from pathlib import Path
from queue import SimpleQueue
import tempfile
import threading
import time
import unittest
from unittest.mock import MagicMock, patch
import wave

from tests import test_operator_foundation as support
from zeno import ears, speech_stream, voice
from zeno.conversation import run_turn


def _write_silence_wav(path: Path, frames: int = 2205) -> None:
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(22050)
        wf.writeframes(b"\x00\x00" * frames)


class VoiceContinuityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        ears._speech_state.update(phase="idle", error="", meter=(0.0, ()), echo=None, spoken="",
                                  recent_spoken=(), play_id=0, first_audio_at=0.0,
                                  spoken_snap=(0, ()))
        ears._close_awake_window()
        self._saved_mode = ears._stream_state.get("mode", "off")
        ears._stream_state.update(last_command="", last_reply="", error="")
        self.addCleanup(lambda: ears._stream_state.__setitem__("mode", self._saved_mode))
        if ears._interrupt_busy.locked():
            try:
                ears._interrupt_busy.release()
            except RuntimeError:
                pass
        def _unlock_int():
            if ears._interrupt_busy.locked():
                try:
                    ears._interrupt_busy.release()
                except RuntimeError:
                    pass
        self.addCleanup(_unlock_int)

    def test_prefetch_does_not_overwrite_currently_playing_spoken_text(self):
        s1 = "First invoice matches order seventeen."
        s2 = "Second sentence prefetched ahead."
        s3 = "Third sentence buffered ahead."
        entered = threading.Event()
        s3_prefetched = threading.Event()
        release = threading.Event()
        observed = {}
        recent_history = []
        snap_checks = []

        def fake_synth(text, profile, emit):
            p = self.root / f"s_{abs(hash(text))}.wav"
            _write_silence_wav(p)
            emit(p)
            if text == s3:
                s3_prefetched.set()
            return 1

        def fake_play(path):
            recent_history.append(ears._speech_state.get("recent_spoken", ()))
            snap_checks.append(ears._speech_state.get("spoken_snap"))
            if not entered.is_set():
                observed["during_s1"] = ears._speech_state.get("spoken", "")
                entered.set()
                release.wait(timeout=3.0)
            return True

        brain = MagicMock()
        brain.voice_on = True
        brain.voice_profile = "zeno"
        q = SimpleQueue()
        for s in (s1, s2, s3, None):
            q.put(s)

        with patch.object(ears, "_should_speak", return_value=True), \
                patch.object(voice, "synthesize_stream", side_effect=fake_synth), \
                patch.object(voice, "play_wav", side_effect=fake_play):
            t = threading.Thread(target=ears._speak_stream_queue, args=(brain, q, "natural", voice.playback_epoch()))
            t.start()
            self.assertTrue(entered.wait(timeout=3.0))
            self.assertTrue(s3_prefetched.wait(timeout=3.0))
            observed["after_prefetch"] = ears._speech_state.get("spoken", "")
            observed["snap_during_s1"] = ears._speech_state.get("spoken_snap")
            release.set()
            t.join(timeout=3.0)
            self.assertFalse(t.is_alive())

        self.assertEqual(observed["during_s1"], s1)
        self.assertEqual(observed["after_prefetch"], s1)
        self.assertEqual(recent_history, [(s1,), (s1, s2), (s2, s3)])
        pid = ears._speech_state.get("play_id")
        self.assertEqual(observed["snap_during_s1"], (pid, (s1,)))
        self.assertEqual(snap_checks, [(pid, (s1,)), (pid, (s1, s2)), (pid, (s2, s3))])
        self.assertEqual(ears._speech_state.get("spoken"), "")
        self.assertEqual(ears._speech_state.get("recent_spoken"), ())
        self.assertEqual(ears._speech_state.get("spoken_snap"), (pid, ()))
        self.assertIsNone(ears._speech_state.get("echo"))

    def test_halt_beats_desktop_substring_and_normalized_echo_suppressed(self):
        stop_ev = threading.Event()
        # "stop" is a substring of "desktop" — halt MUST still stop playback and not re-queue!
        with patch.object(ears, "capture_is_current", return_value=True), \
                patch.object(ears, "mic_enabled", return_value=True), \
                patch("zeno.config.interaction_settings", return_value={"interruptions": True}), \
                patch("zeno.speaker.matches", return_value=True), \
                patch("zeno.speaker.match_outcome", return_value="not_enrolled"), \
                patch.object(ears, "_faster_whisper_transcribe", return_value={"text": "stop"}), \
                patch.object(ears, "_enqueue_wake_item") as enq, \
                patch.object(voice, "stop_playback") as stop_pb:
            self.assertTrue(ears._interrupt_busy.acquire(False))
            ears._interrupt(b"\x00" * 16000, ears._mic_epoch, stop_ev,
                            "Desktop service is ready for $12k.", voice.playback_epoch())
            stop_pb.assert_called_once()
            enq.assert_not_called()

        # TTS-normalized echo from clean_for_speech("$12k") must NOT stop playback!
        expanded = voice.clean_for_speech("$12k")
        self.assertEqual(expanded, "12 thousand dollars")
        with patch.object(ears, "capture_is_current", return_value=True), \
                patch.object(ears, "mic_enabled", return_value=True), \
                patch("zeno.config.interaction_settings", return_value={"interruptions": True}), \
                patch("zeno.speaker.matches", return_value=True), \
                patch("zeno.speaker.match_outcome", return_value="not_enrolled"), \
                patch.object(ears, "_faster_whisper_transcribe", return_value={"text": expanded}), \
                patch.object(voice, "stop_playback") as stop_pb:
            self.assertTrue(ears._interrupt_busy.acquire(False))
            ears._interrupt(b"\x00" * 16000, ears._mic_epoch, stop_ev,
                            "Desktop service is ready for $12k.", voice.playback_epoch())
            stop_pb.assert_not_called()

    def test_tamil_combining_marks_and_tamil_halt(self):
        stop_ev = threading.Event()
        with patch.object(ears, "capture_is_current", return_value=True), \
                patch.object(ears, "mic_enabled", return_value=True), \
                patch("zeno.config.interaction_settings", return_value={"interruptions": True}), \
                patch("zeno.speaker.matches", return_value=True), \
                patch("zeno.speaker.match_outcome", return_value="not_enrolled"), \
                patch.object(ears, "_faster_whisper_transcribe", return_value={"text": "நிறுத்து"}), \
                patch.object(ears, "_enqueue_wake_item") as enq, \
                patch.object(voice, "stop_playback") as stop_pb:
            self.assertTrue(ears._interrupt_busy.acquire(False))
            ears._interrupt(b"\x00" * 16000, ears._mic_epoch, stop_ev,
                            "இன்று வானிலை நன்றாக உள்ளது நிறுத்துங்கள் என்று சொன்னீர்கள்", voice.playback_epoch())
            stop_pb.assert_called_once()
            enq.assert_not_called()

        # Distinct Tamil vowel words sharing consonants ("கால்" vs "கல்") must NOT collide as echo.
        self.assertNotEqual(ears._unicode_tokens("கால்"), ears._unicode_tokens("கல்"))
        (self.root / "speaker.npy").write_bytes(b"ok")
        with patch.object(ears, "capture_is_current", return_value=True), \
                patch.object(ears, "mic_enabled", return_value=True), \
                patch("zeno.config.interaction_settings", return_value={"interruptions": True}), \
                patch("zeno.speaker.profile", return_value=self.root / "speaker.npy"), \
                patch("zeno.speaker.match_outcome", return_value="matched"), \
                patch.object(ears, "_faster_whisper_transcribe", return_value={"text": "கால்"}), \
                patch.object(voice, "stop_playback") as stop_pb:
            self.assertTrue(ears._interrupt_busy.acquire(False))
            ears._interrupt(b"\x00" * 16000, ears._mic_epoch, stop_ev,
                            "கல் என்று சொன்னேன்", voice.playback_epoch())
            stop_pb.assert_called_once()

        # Uncomposed Tamil AU length mark (\u0bd7) and Devanagari matras must stay whole words.
        self.assertEqual(ears._unicode_tokens("\u0b95\u0bd7\u0bb2"), ("\u0b95\u0bd7\u0bb2",))
        self.assertEqual(ears._unicode_tokens("किताब रुको बंद करो"), ("किताब", "रुको", "बंद", "करो"))

    def test_stale_turn1_interrupt_does_not_kill_turn2_and_short_enrolled_stop(self):
        stop_ev = threading.Event()
        # Simulate Turn 1 play_id captured earlier; Turn 2 is now playing (same playback_epoch).
        ears._speech_state["play_id"] = 2
        ears._speech_state["spoken_snap"] = (2, ("new sentence",))
        with patch.object(ears, "capture_is_current", return_value=True), \
                patch.object(ears, "mic_enabled", return_value=True), \
                patch("zeno.config.interaction_settings", return_value={"interruptions": True}), \
                patch("zeno.speaker.matches", return_value=True), \
                patch("zeno.speaker.match_outcome", return_value="not_enrolled"), \
                patch.object(ears, "_faster_whisper_transcribe", return_value={"text": "hey zeno wait"}), \
                patch.object(voice, "stop_playback") as stop_pb:
            self.assertTrue(ears._interrupt_busy.acquire(False))
            ears._interrupt(b"\x00" * 16000, ears._mic_epoch, stop_ev,
                            "old sentence", voice.playback_epoch(), play_id=1)
            stop_pb.assert_not_called()

        # Enrolled short "stop" (too_short) MUST halt; non-halt too_short, different, and unavailable must NOT.
        (self.root / "speaker.npy").write_bytes(b"ok")
        for outcome, heard, should_stop in (
            ("too_short", "stop", True),
            ("too_short", "hey zeno check mail", False),
            ("different", "stop", False),
            ("unavailable", "stop", False),
        ):
            with self.subTest(outcome=outcome, heard=heard), \
                    patch.object(ears, "capture_is_current", return_value=True), \
                    patch.object(ears, "mic_enabled", return_value=True), \
                    patch("zeno.config.interaction_settings", return_value={"interruptions": True}), \
                    patch("zeno.speaker.match_outcome", return_value=outcome), \
                    patch("zeno.speaker.profile", return_value=self.root / "speaker.npy"), \
                    patch.object(ears, "_faster_whisper_transcribe", return_value={"text": heard}), \
                    patch.object(voice, "stop_playback") as stop_pb:
                self.assertTrue(ears._interrupt_busy.acquire(False))
                ears._interrupt(b"\x00" * 12000, ears._mic_epoch, stop_ev,
                                "hello there", voice.playback_epoch())
                if should_stop:
                    stop_pb.assert_called_once()
                else:
                    stop_pb.assert_not_called()

    def test_interrupt_evicts_oldest_when_queue_full(self):
        import queue
        q = queue.Queue(maxsize=4)
        for i in range(4):
            q.put_nowait((None, float(i), ears._mic_epoch, f"old {i}"))
        stop_ev = threading.Event()
        with patch.dict(ears._wake_service, {"queue": q}), \
                patch.object(ears, "capture_is_current", return_value=True), \
                patch.object(ears, "mic_enabled", return_value=True), \
                patch("zeno.config.interaction_settings", return_value={"interruptions": True}), \
                patch("zeno.speaker.match_outcome", return_value="not_enrolled"), \
                patch.object(ears, "_faster_whisper_transcribe", return_value={"text": "hey zeno check mail"}), \
                patch.object(voice, "stop_playback"):
            self.assertTrue(ears._interrupt_busy.acquire(False))
            ears._interrupt(b"\x00" * 16000, ears._mic_epoch, stop_ev,
                            "something else", voice.playback_epoch())
        items = [q.get_nowait()[3] for _ in range(q.qsize())]
        self.assertIn("hey zeno check mail", items)
        self.assertNotIn("old 0", items)

        # Deterministic mutual-exclusion proof: _enqueue_segment cannot steal a slot mid-eviction.
        import queue as _qmod
        in_evict = threading.Event()
        let_evict_finish = threading.Event()
        seg_done = threading.Event()
        first = {"hit": False}
        q_full = _qmod.Queue(maxsize=4)
        for i in range(4):
            q_full.put_nowait((None, float(i), ears._mic_epoch, f"fill {i}"))
        orig_q_get = q_full.get_nowait
        def slow_full_get():
            item = orig_q_get()
            if not first["hit"]:
                first["hit"] = True
                in_evict.set()
                let_evict_finish.wait(timeout=2.0)
            return item
        q_full.get_nowait = slow_full_get
        with patch.dict(ears._wake_service, {"queue": q_full}):
            t_wake = threading.Thread(target=ears._enqueue_wake_item,
                                      args=((None, 99.0, ears._mic_epoch, "barge-in"),))
            t_seg = threading.Thread(target=lambda: (ears._enqueue_segment(b"seg", 100.0), seg_done.set()))
            t_wake.start()
            self.assertTrue(in_evict.wait(timeout=2.0))
            t_seg.start()
            self.assertFalse(seg_done.wait(timeout=0.08))  # Blocked on _queue_lock until wake completes
            let_evict_finish.set()
            t_wake.join(timeout=2.0)
            t_seg.join(timeout=2.0)
        final_items = [q_full.get_nowait() for _ in range(q_full.qsize())]
        self.assertTrue(any(it[0] is None and it[3] == "barge-in" for it in final_items))
        self.assertTrue(any(it[0] == b"seg" for it in final_items))

    def test_tamil_clock_voice_speaks_time_not_no_records(self):
        fx = support.Foundation("test_dashboard_real_entry")
        fx.setUp()
        self.addCleanup(fx.doCleanups)
        turn = run_turn(fx.brain, "மணி என்ன?", channel="voice")
        spoken = turn.get("spoken_reply") or ""
        self.assertEqual((turn.get("trace") or {}).get("operation"), "tamil.clock")
        self.assertNotIn("பதிவுகள் எதுவும் இல்லை", spoken)
        self.assertNotIn("பதிவுகள் எதுவும் இல்லை", turn["reply"])
        self.assertTrue("மணி" in turn["reply"] or "இப்போது" in turn["reply"], turn["reply"])

    def test_affirmative_after_question_and_punctuated_exit_and_abbreviations(self):
        # 1. Word-boundary abbreviations stay together; ordinary words ending in -st. and standalone No. split!
        sample = "Your meeting is at 3 p.m. with Dr. Rahul at 9 a.m. tomorrow."
        self.assertEqual(len(ears._spoken_sentences(sample)), 1)
        self.assertEqual(len(speech_stream._split_sentences(sample)), 1)
        self.assertEqual(len(ears._spoken_sentences("I checked your list. You have three tasks.")), 2)
        self.assertEqual(len(speech_stream._split_sentences("Run the test. Then check the rest.")), 2)
        self.assertTrue(speech_stream._feed_speakable("That is the best."))
        self.assertEqual(len(speech_stream._split_sentences("Is that all? No. Let me check the cost.")), 3)
        self.assertTrue(speech_stream._feed_speakable("Well, no."))
        self.assertFalse(speech_stream._feed_speakable("No."))  # 3 chars < _SPOKEN minimum of 4
        self.assertEqual(len(speech_stream._split_sentences("Order No. 5 is ready.")), 1)
        self.assertFalse(speech_stream._feed_speakable("Meet Dr."))

        # 2. Punctuated exit stops converse_loop without calling run_turn
        with patch.object(ears, "run_turn", side_effect=AssertionError("should exit")) as rt:
            res = ears.converse_loop(MagicMock(voice_on=False), max_turns=3,
                                     listen_fn=lambda timeout_s=10: {"ok": True, "text": "Stop."})
        self.assertEqual(res["turns"], 0)
        rt.assert_not_called()

        # 3. Two consecutive yes/no questions both dispatch run_turn on "yes"
        brain = MagicMock()
        brain.voice_on = False
        now = time.time()
        ears._stream_state.update(awake_until=now + 10, awake_deadline=now + 30,
                                  followups_left=2, waiting_for_first=False,
                                  last_reply="Should I check your inbox?")
        replies = iter([
            {"reply": "Read the first email?", "spoken_reply": "Read the first email?"},
            {"reply": "Done reading.", "spoken_reply": "Done reading."},
        ])
        with patch.object(ears, "mic_enabled", return_value=True), \
                patch.object(ears, "run_turn", side_effect=lambda *a, **kw: next(replies)) as rt, \
                patch.object(ears, "_speak_reply"):
            ears._handle_utterance(brain, "yes", heard_at=now)
            ears._handle_utterance(brain, "yes", heard_at=now + 0.1)
        self.assertEqual(rt.call_count, 2)

        # 4. Non-wake identical non-affirmative repeat restores followups_left and skips run_turn
        ears._stream_state.update(awake_until=now + 10, awake_deadline=now + 30,
                                  followups_left=2, waiting_for_first=False,
                                  last_command="check inbox", last_reply="Two emails.")
        with patch.object(ears, "mic_enabled", return_value=True), \
                patch.object(ears, "run_turn") as rt, \
                patch.object(ears, "_speak_reply"):
            ears._handle_utterance(brain, "check inbox", heard_at=now)
        rt.assert_not_called()
        self.assertEqual(ears._stream_state["followups_left"], 2)

    def test_capture_turn_retry_preserves_cloud_flag(self):
        calls = []
        def fake_whisper(timeout_s, cancelled, *, cloud=False):
            calls.append(cloud)
            return {"ok": False, "engine": "faster-whisper-base.en"} if len(calls) == 1 else {"ok": True, "text": "hi", "engine": "cloud"}
        with patch.object(ears, "_streaming_available", return_value=True), \
                patch.object(ears, "_listen_mic_whisper", side_effect=fake_whisper):
            res = ears._capture_turn(10, "en-US", lambda: False, cloud=True)
        self.assertTrue(res["ok"])
        self.assertEqual(calls, [True, True])

    def test_start_wake_service_honest_when_stopping(self):
        ev = threading.Event()
        ev.set()
        release = threading.Event()
        self.addCleanup(release.set)
        blocker = threading.Thread(target=release.wait, args=(5.0,), daemon=True)
        blocker.start()
        with patch.dict(ears._wake_service, {"thread": blocker, "stop": ev}), \
                patch.object(ears, "mic_enabled", return_value=True), \
                patch.object(ears, "_streaming_available", return_value=True):
            out = ears.start_wake_service(MagicMock())
        self.assertFalse(out["ok"])
        self.assertIn("stopping", out["detail"].lower())
        release.set()
        blocker.join(timeout=1.0)

    def test_voice_synthesize_took_s_includes_synthesis_time(self):
        saved_latched = set(voice._tts_latched)
        saved_failures = dict(voice._tts_failures)
        voice._tts_latched.clear()
        voice._tts_failures.clear()
        def _restore():
            voice._tts_latched.clear()
            voice._tts_latched.update(saved_latched)
            voice._tts_failures.clear()
            voice._tts_failures.update(saved_failures)
        self.addCleanup(_restore)

        def slow_synth(text, profile, raw):
            time.sleep(0.12)
            _write_silence_wav(raw)
            return True
        with patch.object(voice, "DATA_DIR", self.root), \
                patch.object(voice, "voice_is_local", return_value=True), \
                patch("zeno.cloud_speech.selected_provider", return_value=""), \
                patch.object(voice, "_synth_sapi", side_effect=slow_synth), \
                patch.object(voice, "kokoro_ready", return_value=False), \
                patch.object(voice, "_synth_piper", return_value=False), \
                patch.object(voice, "_synth_espeak", return_value=False):
            res = voice.synthesize("Test latency timing", "zeno", out_wav=self.root / "lat.wav")
        self.assertTrue(res["ok"])
        self.assertGreaterEqual(res["took_s"], 0.1)

    def test_streaming_converse_exit_phrase_sets_stop(self):
        stop_ev = threading.Event()
        ears._stream_state["mode"] = "converse"
        with patch.object(ears, "DATA_DIR", self.root), \
                patch.object(ears, "capture_is_current", return_value=True), \
                patch("zeno.keyword.detected", return_value=False), \
                patch("zeno.speaker.matches", return_value=True), \
                patch("zeno.speaker.match_outcome", return_value="matched"), \
                patch.object(ears, "transcribe_file", return_value={"ok": True, "text": "Stop."}), \
                patch.object(ears, "run_turn") as rt:
            ears._transcribe_segment(MagicMock(), b"\x00\x01" * 8000, time.time(), ears._mic_epoch, stop_ev)
        self.assertTrue(stop_ev.is_set())
        rt.assert_not_called()

    def test_stream_thread_device_switch_reopen_and_preserves_interrupt_error(self):
        import types
        opens = []
        stop_ev = threading.Event()
        ready_ev = threading.Event()
        dev_seq = iter(["dev-a", "dev-a", "dev-b", "dev-b"])
        last_dev = {"v": "dev-a"}
        dev_calls = {"n": 0}
        def fake_dev():
            dev_calls["n"] += 1
            try:
                last_dev["v"] = next(dev_seq)
            except StopIteration:
                pass
            return last_dev["v"]

        class FakeStream:
            active = True
            def __init__(self, **kw):
                opens.append(kw)
                if len(opens) == 2:
                    stop_ev.set()
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False

        fake_sd = types.SimpleNamespace(InputStream=FakeStream)
        mono = {"t": 0.0}
        def fake_mono():
            mono["t"] += 0.4
            return mono["t"]
        # First open must clear a stale capture error; second reopen (after _interrupt sets a non-capture error) must keep it.
        stop_ev1 = threading.Event()
        ready_ev1 = threading.Event()
        ears._stream_state["error"] = ""
        def close_after_open(_t):
            self.assertEqual(ears._stream_state["error"], "")
            stop_ev1.set()
            return True
        class OneShotStream(FakeStream):
            def __enter__(self):
                # Set after _stream_thread()'s entry reset so lines 1641-1642 must clear it.
                ears._stream_state["error"] = "Microphone capture failed: stale error."
                return self
        with patch.dict("sys.modules", {"sounddevice": types.SimpleNamespace(InputStream=OneShotStream)}), \
                patch.object(ears, "mic_enabled", return_value=True), \
                patch.object(ears, "_input_device", return_value="dev-a"), \
                patch.object(ears, "_stream_input", return_value=({}, lambda d: b"")), \
                patch.object(stop_ev1, "wait", side_effect=close_after_open):
            ears._stream_thread(MagicMock(_speaking=False), stop_ev1, ready_ev1)
        self.assertEqual(ears._stream_state["error"], "")

        opens.clear()
        dev_calls["n"] = 0
        dev_seq_iter = iter(["dev-a", "dev-a", "dev-b", "dev-b"])
        last_dev["v"] = "dev-a"
        def fake_dev2():
            dev_calls["n"] += 1
            try:
                last_dev["v"] = next(dev_seq_iter)
            except StopIteration:
                pass
            return last_dev["v"]
        def inject_err(_t):
            if len(opens) == 1 and not ears._stream_state["error"]:
                ears._stream_state["error"] = "Interruption unavailable. Check local speech in System."
            return stop_ev.is_set()
        with patch.dict("sys.modules", {"sounddevice": fake_sd}), \
                patch.object(ears, "mic_enabled", return_value=True), \
                patch.object(ears, "_input_device", side_effect=fake_dev2), \
                patch.object(ears, "_stream_input", return_value=({}, lambda d: b"")), \
                patch.object(ears.time, "monotonic", side_effect=fake_mono), \
                patch.object(stop_ev, "wait", side_effect=inject_err):
            ears._stream_thread(MagicMock(_speaking=False), stop_ev, ready_ev)
        self.assertEqual(len(opens), 2)
        self.assertEqual(ears._stream_state["error"], "Interruption unavailable. Check local speech in System.")
        self.assertLessEqual(dev_calls["n"], 5)

    def test_listen_for_turn_interrupts_preparing_phase(self):
        ears._speech_state["phase"] = "preparing"
        def fake_stop():
            ears._speech_state["phase"] = "idle"
        with patch.object(ears, "capture_is_current", return_value=True), \
                patch.object(voice, "stop_playback", side_effect=fake_stop) as stop_pb, \
                patch.object(ears, "listen_once", return_value={"ok": True, "text": "hello"}) as lo:
            res = ears.listen_for_turn(timeout_s=5)
        self.assertTrue(res["ok"])
        stop_pb.assert_called_once()
        lo.assert_called_once_with(timeout_s=5)

    def test_begin_playback_swaps_echo_atomically(self):
        wav = self.root / "ref.wav"
        _write_silence_wav(wav)
        old_echo = object()
        ears._speech_state["echo"] = old_echo
        def fail_echo(path):
            self.assertIs(ears._speech_state["echo"], old_echo)
            raise RuntimeError("boom")
        with patch("zeno.config.interaction_settings", return_value={"interruptions": True}), \
                patch("zeno.speaker.Echo", side_effect=fail_echo), \
                patch.object(voice, "playback_levels", return_value=()):
            ears._begin_playback(wav)
        self.assertIsNone(ears._speech_state["echo"])

    def test_play_wav_numeric_output_device_and_popen_cancel_without_turn(self):
        import types
        wav = self.root / "out.wav"
        _write_silence_wav(wav)
        seen_devices = []
        class FakeOut:
            def __init__(self, **kw):
                seen_devices.append(kw["device"])
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False
            def write(self, data):
                pass
            def abort(self):
                pass
        fake_sd = types.SimpleNamespace(RawOutputStream=FakeOut)
        with patch.dict("sys.modules", {"sounddevice": fake_sd}), \
                patch.object(voice, "load_settings", return_value={"audio": {"output_device": "2"}}):
            self.assertTrue(voice.play_wav(wav))
        self.assertEqual(seen_devices, [2])

        started_poll = threading.Event()
        class FakeProc:
            returncode = 0
            def __init__(self, *a, **kw):
                self.killed = False
            def __enter__(self):
                return self
            def __exit__(self, *a):
                return False
            def poll(self):
                started_poll.set()
                return 0 if self.killed else None
            def kill(self):
                self.killed = True
        proc = FakeProc()
        with patch.object(voice, "load_settings", return_value={"audio": {"output_device": "default"}}), \
                patch.object(voice.sys, "platform", "linux"), \
                patch.object(voice.shutil, "which", return_value="/usr/bin/aplay"), \
                patch.object(voice.subprocess, "Popen", return_value=proc):
            t = threading.Thread(target=lambda: (started_poll.wait(timeout=2.0), voice.stop_playback()))
            t.start()
            self.assertTrue(voice.play_wav(wav))
            t.join(timeout=2.0)
        self.assertTrue(proc.killed)

        # Non-ASCII digit (superscript 2) must not crash int() parsing inside play_wav.
        seen_devices.clear()
        with patch.dict("sys.modules", {"sounddevice": fake_sd}), \
                patch.object(voice, "load_settings", return_value={"audio": {"output_device": "²"}}):
            self.assertTrue(voice.play_wav(wav))
        self.assertEqual(seen_devices, ["²"])

    def test_early_speech_chunked_no_and_boundary_echo_and_speak_reply_snap(self):
        # 1. Chunked "Order No. " + "5 is ready. " stays merged as one utterance.
        es = speech_stream.EarlySpeech(MagicMock(voice_on=False), "check order")
        with patch.object(es, "_queue") as q_mock:
            es.feed("Order No. ")
            q_mock.assert_not_called()
            es.feed("5 is ready. ")
            q_mock.assert_called_once_with("Order No. 5 is ready.")

        # 2. Echo spanning the boundary of recent_spoken (s1, s2) is suppressed.
        stop_ev = threading.Event()
        with patch.object(ears, "capture_is_current", return_value=True), \
                patch.object(ears, "mic_enabled", return_value=True), \
                patch("zeno.config.interaction_settings", return_value={"interruptions": True}), \
                patch("zeno.speaker.match_outcome", return_value="not_enrolled"), \
                patch.object(ears, "_faster_whisper_transcribe",
                             return_value={"text": "order seventeen second sentence"}), \
                patch.object(voice, "stop_playback") as stop_pb:
            self.assertTrue(ears._interrupt_busy.acquire(False))
            ears._interrupt(b"\x00" * 16000, ears._mic_epoch, stop_ev,
                            ("First invoice matches order seventeen.", "Second sentence follows."),
                            voice.playback_epoch())
            stop_pb.assert_not_called()

        # 3. _speak_reply single-sentence path populates spoken_snap atomically and resets after echo=None.
        seen_snap = []
        brain = MagicMock(voice_on=True, voice_profile="zeno")
        def fake_speak(text, profile=None):
            seen_snap.append(ears._speech_state["spoken_snap"])
            return {"ok": True, "played": True}
        with patch.object(ears, "_should_speak", return_value=True), \
                patch.object(voice, "speak", side_effect=fake_speak):
            ears._speak_reply(brain, "Short reply.")
        pid = ears._speech_state["play_id"]
        self.assertEqual(seen_snap, [(pid, ("Short reply.",))])
        self.assertEqual(ears._speech_state["spoken_snap"], (pid, ()))
        self.assertIsNone(ears._speech_state["echo"])

    def test_edge_stream_emit_aborts_if_local_flips_after_final_chunk(self):
        import types
        checks = iter([False, False, True])
        emitted = []
        class FakeComm:
            def __init__(self, *a, **kw):
                pass
            async def stream(self):
                yield {"type": "audio", "data": b"\x00\x01\x02\x03"}
        fake_edge = types.SimpleNamespace(Communicate=FakeComm)
        fake_mini = types.SimpleNamespace(SampleFormat=types.SimpleNamespace(SIGNED16=1),
                                          decode=lambda *a, **kw: (_ for _ in ()).throw(AssertionError("should not decode")))
        with patch.dict("sys.modules", {"edge_tts": fake_edge, "miniaudio": fake_mini}), \
                patch.object(voice, "voice_is_local", side_effect=lambda: next(checks, True)), \
                patch.object(voice, "combined_edge_rate", return_value=""):
            voice._edge_stream_emit("hello", {"edge_voice": "en-GB-OliverNeural"}, emitted.append)
        self.assertEqual(emitted, [])


if __name__ == "__main__":
    unittest.main()
