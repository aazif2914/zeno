"""Offline regressions for the new runtime, memory and optional connections."""
from datetime import date
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Thread
from types import SimpleNamespace
from unittest import TestCase, mock
from xml.etree.ElementTree import fromstring
from zipfile import ZipFile
import base64
import hashlib
import wave

from zeno import app_usage, cloud_speech, config, daily_context, everyday, google_workspace, initiative
from zeno import plugin_sandbox, turn_lifecycle
from zeno.brain import Brain
from zeno.conversation import run_turn
from zeno.memory import Memory
from zeno.second_brain import SecondBrain


class DeepPlanTests(TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        patch = mock.patch.object(config, "CONFIG_DIR", self.root / "config")
        patch.start()
        self.addCleanup(patch.stop)
        self.memory = Memory(self.root / "workspace" / "zeno.db")
        self.addCleanup(self.memory.close)

    def test_owner_and_daily_timeline_persist_corrections_without_credentials(self):
        daily_context.save_owner(self.memory, {"name": "Arin", "role": "Designer", "tone": "Brief"})
        self.memory.save_companion_detail("name", "Ada")
        self.memory.save_turn("Draft the project checklist", "Here it is.", "text")
        self.memory.save_turn("set gemini api key my-secret-fixture-0123", "done", "text")
        with self.assertRaises(ValueError):
            daily_context.save_owner(self.memory, {"goals": "OTP: 123456"})
        reopened = Memory(self.memory.db_path)
        self.addCleanup(reopened.close)
        self.assertIn("Ada", initiative.welcome(reopened)["title"])
        day = daily_context.timeline(reopened)
        self.assertEqual([row["text"] for row in day["items"]], ["Draft the project checklist"])
        self.assertEqual(daily_context.owner(reopened)["tone"], "Brief")

    def test_owner_editor_preserves_chat_correction_when_only_tone_changes(self):
        brain = Brain(self.memory)
        before = daily_context.save_owner(self.memory, {"name": "Arin", "tone": "Brief"})
        run_turn(brain, "Call me Ada", "text")
        self.assertEqual(daily_context.owner(self.memory)["name"], "Ada")
        saved = daily_context.save_owner(self.memory, {
            "name": before["name"], "original_name": before["name"], "tone": "Warm",
        })
        self.assertEqual((saved["name"], saved["tone"]), ("Ada", "Warm"))
        reopened = Memory(self.memory.db_path)
        self.addCleanup(reopened.close)
        self.assertIn("Ada", initiative.welcome(reopened)["title"])
        renamed = daily_context.save_owner(reopened, {"name": "Ari", "original_name": "Ada"})
        self.assertEqual(renamed["name"], "Ari")

    def test_usage_idle_pause_and_daily_deduplication(self):
        self.assertFalse(self.memory.app_usage_enabled())
        self.memory.set_app_usage(True)
        stop = mock.Mock()
        stop.wait.side_effect = [False, False, False, True]
        sample = mock.Mock(side_effect=[("browser.exe", 120_000), ("editor.exe", 3), ("editor.exe", 3)])
        with mock.patch.object(app_usage.time, "time", return_value=110.0):
            app_usage.poll(self.memory, stop, sample=sample)
        self.assertEqual(self.memory.app_usage_for(date.today().isoformat()), [{"app": "editor.exe", "seconds": 5}])

    def test_note_evidence_normalizes_names_and_cites_only_reviewed_notes(self):
        notes = SecondBrain(":memory:", seed=False)
        self.addCleanup(notes.close)
        ready = notes.save("business", "Workshop owner", "Ada owns the workshop.")
        pending = notes.save("business", "Proposed organizer", "Unverified change.", status="review")
        for name in ("Ada", " ADA "):
            notes.add_assertion(ready, name, "person", "works_on", "Workshop", "project")
        notes.add_assertion(pending, "Ari", "person", "works_on", "Workshop", "project")
        related = notes.graph(focus=ready)["entities"]
        self.assertEqual(len(related), 1)
        self.assertEqual(related[0]["note_id"], ready)
        self.assertIn("Ada works on Workshop", notes.context_for(f"Using my saved note #{ready}")[0]["text"])
        self.assertEqual(notes.context_for(f"Using my saved note #{pending}"), [])
        self.assertTrue(notes.remove_assertion(ready, related[0]["id"]))
        self.assertEqual(notes.graph(focus=ready)["entities"], [])

    def test_hybrid_search_drops_stale_and_unreviewed_vectors(self):
        notes = SecondBrain(":memory:", seed=False)
        self.addCleanup(notes.close)
        saved = notes.save("business", "Visitor flow", "People entering and leaving the room.")
        notes.save("business", "Untrusted", "An unreviewed item.", status="review")
        with mock.patch("zeno.memory_search.local_embeddings", return_value=[(1.0, 0.0)]):
            self.assertEqual(notes.reindex_embeddings(), 1)
            hits, used = notes.hybrid_recall("footfall", status="recallable")
            self.assertTrue(used)
            self.assertEqual([item["id"] for item in hits], [saved])
            notes.save("business", "Visitor flow", "The room is now closed.")
            self.assertEqual(notes.hybrid_recall("footfall", status="recallable"), ([], False))

    def test_ordinary_questions_find_notes_with_or_without_local_embeddings(self):
        brain = Brain(self.memory)
        sb = brain.second_brain
        sb.save("general", "Orchid", "The pot is green.")
        sb.save("general", "Rose", "The pot is blue.", status="review")
        self.assertIn("The pot is green", sb.context_for("Tell me about Orchid")[0]["text"])
        self.assertEqual(sb.context_for("Tell me about Rose"), [])
        with mock.patch("zeno.memory_search.local_embeddings", return_value=[(1.0, 0.0)]) as embed:
            sb.reindex_embeddings()
            sb.set_semantic_chat(True)
            with mock.patch("zeno.brain.call_brain", return_value={"content": "The pot is green. [S1]"}) as model:
                run_turn(brain, "What container was that flower in?", "text")
            self.assertIn("The pot is green", model.call_args.args[0])
            self.assertNotIn("The pot is blue", model.call_args.args[0])
            self.assertEqual(embed.call_count, 2)

    def test_cancel_waiting_model_discards_late_tool_proposal(self):
        from zeno.conversation import is_thinking

        brain = Brain(self.memory)
        waiting, release = Event(), Event()
        result = []
        def delayed(*args, **kwargs):
            waiting.set()
            release.wait(5)
            return {"tool_calls": [{"name": "save_memory", "arguments": {"fact": "injected"}}]}
        with mock.patch("zeno.brain.call_brain", side_effect=delayed), \
             mock.patch("zeno.chat_tools.execute_tool_call") as execute:
            worker = Thread(target=lambda: result.append(run_turn(brain, "How do telescopes work?", "text")))
            worker.start()
            try:
                self.assertTrue(waiting.wait(5))
                state = turn_lifecycle.snapshot(brain)[0]
                self.assertEqual(state["phase"], "thinking")
                self.assertTrue(turn_lifecycle.cancel(brain, state["id"]))
                self.assertFalse(is_thinking())
            finally:
                release.set()
                worker.join(5)
            execute.assert_not_called()
        self.assertEqual(result[0]["status"], "cancelled")
        self.assertEqual(self.memory.recent_turns(), [])

    def test_cancel_after_early_audio_stops_playback_and_router_fallback(self):
        import sys
        from zeno.providers.base import reply_text_sink

        brain = Brain(self.memory)
        brain.voice_on = True
        config.set_companion(voice_replies=True)
        playing, stopped, release = Event(), Event(), Event()
        result = []
        audio = self.root / "sentence.wav"
        with wave.open(str(audio), "wb") as wav:
            wav.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
            wav.writeframes(b"\0\0" * 24000)

        def play(path, flags):
            (stopped if path is None else playing).set()

        def stream(*args, **kwargs):
            reply_text_sink.get()("The answer starts here. ")
            release.wait(5)
            return {"content": "The answer starts here. The late ending must be ignored."}

        def synthesize(text, profile, emit):
            emit(audio)
            return 1

        with ExitStack() as stack:
            stack.enter_context(mock.patch.dict(sys.modules, {
                "winsound": SimpleNamespace(PlaySound=play, SND_FILENAME=1, SND_ASYNC=2),
            }))
            stack.enter_context(mock.patch("zeno.voice.sys.platform", "win32"))
            stack.enter_context(mock.patch("zeno.voice.synthesize_stream", side_effect=synthesize))
            stack.enter_context(mock.patch("zeno.providers.router.resolve_key", return_value="test-key"))
            stack.enter_context(mock.patch("zeno.providers.router.call_streaming", side_effect=stream))
            fallback = stack.enter_context(mock.patch("zeno.providers.router.call_service"))
            worker = Thread(target=lambda: result.append(run_turn(
                brain, "Tell me a short story about a telescope.", "voice", early_voice=True)))
            worker.start()
            try:
                self.assertTrue(playing.wait(4))
                state = turn_lifecycle.snapshot(brain)[0]
                self.assertEqual(state["phase"], "speaking")
                self.assertTrue(state["cancellable"])
                self.assertTrue(turn_lifecycle.cancel(brain, state["id"]))
                self.assertTrue(stopped.wait(2))
            finally:
                release.set()
                worker.join(5)
            fallback.assert_not_called()
        self.assertEqual(result[0]["status"], "cancelled")
        self.assertEqual(self.memory.recent_turns(), [])

    def test_cloud_speech_uses_selected_engine_and_private_disables_transport(self):
        audio = self.root / "preview.wav"
        with mock.patch.dict("os.environ", {"ELEVENLABS_API_KEY":"fixture-key-for-voice"}), \
             mock.patch("zeno.voice.voice_is_local", return_value=False), \
             mock.patch("zeno.cloud_speech._request", return_value=SimpleNamespace(content=b"\x01\x00"*100)) as request:
            cloud_speech.update(tts="elevenlabs", stt="", provider="elevenlabs", voice_id="fixture-id")
            self.assertEqual(cloud_speech.synthesize("One two three", audio), "cloud-elevenlabs")
            self.assertIn("/fixture-id", request.call_args.args[0])
            with wave.open(str(audio), "rb") as result:
                self.assertEqual(result.getnframes(), 100)
            request.reset_mock()
            with mock.patch("zeno.voice.voice_is_local", return_value=True):
                self.assertIsNone(cloud_speech.synthesize("Private", audio))
            request.assert_not_called()

    def test_cloud_speech_rate_limit_uses_local_voice_until_retry_after(self):
        from zeno import voice

        audio = self.root / "rate-limit.wav"
        cloud_speech.update(tts="elevenlabs", stt="", provider="elevenlabs",
                            key="fixture-audio-key", voice_id="fixture-id")
        remote = mock.MagicMock()
        remote.__enter__.return_value = remote
        remote.post.side_effect = [
            SimpleNamespace(status_code=429, headers={"Retry-After": "15"}),
            SimpleNamespace(status_code=200, content=b"\x01\x00" * 100),
        ]
        now = 100

        def synth_local(text, profile, destination):
            with wave.open(str(destination), "wb") as wav:
                wav.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
                wav.writeframes(b"\x01\x00" * 100)
            return True

        with mock.patch.object(cloud_speech, "_limited_until", {}), \
             mock.patch.object(cloud_speech, "monotonic", side_effect=lambda: now), \
             mock.patch("zeno.cloud_speech.requests.Session", return_value=remote), \
             mock.patch("zeno.voice.voice_is_local", return_value=False), \
             mock.patch("zeno.voice.kokoro_ready", return_value=False), \
             mock.patch("zeno.voice._ordered_engines", return_value=[("windows-sapi", synth_local)]), \
             mock.patch("zeno.voice.DATA_DIR", self.root):
            self.assertEqual(voice.synthesize("First sentence", out_wav=audio)["engine"], "windows-sapi")
            now = 114
            self.assertEqual(voice.synthesize("Second sentence", out_wav=audio)["engine"], "windows-sapi")
            self.assertEqual(remote.post.call_count, 1)
            self.assertEqual(cloud_speech.status()["cooldown"]["elevenlabs"], 1)
            now = 115
            self.assertEqual(voice.synthesize("Third sentence", out_wav=audio)["engine"], "cloud-elevenlabs")
            self.assertEqual(remote.post.call_count, 2)

    def test_google_connector_creates_only_a_draft_and_masks_token(self):
        payload = {"to": "owner@example.org", "subject": "Fixture", "message": "Review this."}
        with mock.patch("zeno.google_workspace._request", return_value={"id": "fixture-draft"}) as request, \
             mock.patch("zeno.google_workspace._token", return_value="0123456789fixture-token"):
            self.assertNotIn("0123456789", str(google_workspace.status()))
            aid = Brain(self.memory)._request_approval("google_workspace_draft", "Fixture draft", payload).approval_id
            brain = Brain(self.memory)
            request.assert_not_called()
            self.assertEqual(brain._decide_action(aid, True).status, "done")
            method, url = request.call_args.args
            self.assertEqual(method, "POST")
            self.assertTrue(url.endswith("/drafts"))
            raw = base64.urlsafe_b64decode(request.call_args.kwargs["json"]["message"]["raw"])
            self.assertIn(b"Review this.", raw)
            request.assert_called_once()

    def test_windows_sandbox_maps_only_staged_inputs_read_only(self):
        path = self.root / "python.zip"
        with ZipFile(path, "w") as bundle:
            for entry in ("python.exe", "python313.dll", "python313.zip", "../project.py", "python313._pth"):
                bundle.writestr(entry, "fixture")
        staged = self.root / "sandbox input & dependencies"
        staged.mkdir()
        plugin_sandbox._extract(path, staged, hashlib.sha256(path.read_bytes()).hexdigest())
        self.assertEqual({item.name for item in staged.iterdir()},
                         {"python.exe", "python313.dll", "python313.zip", "python313._pth"})
        root = fromstring(plugin_sandbox._configuration(staged))
        for field in ("Networking", "AudioInput", "VideoInput", "ClipboardRedirection"):
            self.assertEqual(root.findtext(field), "Disable")
        self.assertEqual(root.findtext("MappedFolders/MappedFolder/HostFolder"), str(staged))
        self.assertEqual(root.findtext("MappedFolders/MappedFolder/ReadOnly"), "true")
        self.assertTrue(self.memory.consume_tool_slot("sandbox_plugin", 60))
        self.assertFalse(self.memory.consume_tool_slot("sandbox_plugin", 60))

    def test_browser_refuses_cluster_and_cross_origin_navigation(self):
        with self.assertRaises(ValueError):
            everyday.browser_link_request("https://127.0.0.1/secrets", "Config")
        self.assertFalse(everyday._same_origin("https://example.org", "https://foo.example.org"))
        self.assertTrue(everyday._same_origin("https://example.org:443/start", "https://example.org/document"))



    def test_pulse_dismissal_is_saved_and_kept_out_of_greetings(self):
        settings = {"suggestions": True, "quiet_nights": False, "learn_routines": True}
        with mock.patch("zeno.config.interaction_settings", return_value=settings), \
             mock.patch("zeno.perception.top_commands", return_value=[{"command": "briefing", "count": 6}]), \
             mock.patch("zeno.initiative.attention", return_value=None):
            self.assertEqual(initiative.pulse(self.memory)[0]["id"], "briefing")
            self.assertNotIn("schedule", initiative.greeting(self.memory))
            initiative.dismiss_pulse(self.memory, "briefing")
            reopened = Memory(self.memory.db_path)
            self.addCleanup(reopened.close)
            self.assertEqual(initiative.pulse(reopened), [])

    def test_subtitle_translation_stays_local_and_writes_valid_srt(self):
        source = self.root / "sample.wav"
        source.write_bytes(b"fixture audio")
        recognizer = mock.Mock()
        recognizer.transcribe.return_value = ([SimpleNamespace(start=.2, end=1.95, text=" Hello. ")], None)
        with mock.patch("zeno.ears._whisper_model", return_value=recognizer) as model:
            self.assertEqual(everyday.english_subtitles(source),
                             "1\n00:00:00,200 --> 00:00:01,950\nHello.\n")
        model.assert_called_once_with("base", local_only=True)
        self.assertEqual(recognizer.transcribe.call_args.kwargs["task"], "translate")


    def test_named_desktop_request_uses_approval_and_exact_button(self):
        brain = Brain(self.memory)
        with mock.patch("zeno.desktop_access.windows", return_value={"ok": True,
                "windows": [{"hwnd": 101, "title": "Fixture editor"}]}), \
             mock.patch("zeno.desktop_access.buttons", return_value={"ok": True, "pid": 502,
                "buttons": [{"name": "Save", "runtime_id": "1,22"}]}), \
             mock.patch("zeno.desktop_access.invoke", return_value={"ok": True, "detail": "Invoked Save"}) as invoke:
            requested = brain.handle("click button Save in Fixture editor")
            invoke.assert_not_called()
            self.assertEqual(requested.status, "waiting_approval")
            outcome = brain._decide_action(requested.approval_id, True)
            self.assertEqual(outcome.status, "done")
            invoke.assert_called_once_with({"name": "Save", "runtime_id": "1,22", "hwnd": 101, "pid": 502})
