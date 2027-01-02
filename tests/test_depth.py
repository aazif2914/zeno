"""Depth pass: streaming conversation, vision watch, skill discovery,
heal sentry, circuit SVG, PDF tools, Spotify/smart-home depth, Gmail,
imaging, DM, shopping, reverse triage, Tuya, phone calls, undo, MCP files."""
import importlib.util
import json
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from zeno import commerce2, devtools, ears, perception, skills as skills_mod
from zeno.circuit import advise
from zeno.heal import install_sentry, uninstall_sentry
from zeno.memory import Memory
from zeno.orchestrator import build_plan
from zeno.workstation import move_to_trash, undo_last


class _FakeStream:
    instances = []

    def __init__(self, **kwargs):
        self.callback = kwargs.get("callback")
        _FakeStream.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class StreamingConverseTests(unittest.TestCase):
    def setUp(self):
        _FakeStream.instances = []
        self.fake_sd = types.ModuleType("sounddevice")
        self.fake_sd.InputStream = _FakeStream
        # Constant DC blocks exercise the fallback, not speech classification.
        # Restore only the stub. Removing a newly imported NumPy breaks its next import.
        missing = object()
        original = sys.modules.get("faster_whisper.vad", missing)
        if original is missing:
            self.addCleanup(sys.modules.pop, "faster_whisper.vad", None)
        else:
            self.addCleanup(sys.modules.__setitem__, "faster_whisper.vad", original)
        sys.modules["faster_whisper.vad"] = None

    def tearDown(self):
        ears.stop_wake_service()

    @unittest.skipUnless(importlib.util.find_spec("numpy"), "numpy optional")
    def test_streaming_converse_turn(self):
        import numpy as np

        brain = Mock()
        brain._speaking = False
        brain.voice_on = True
        brain.voice_profile = None
        brain.handle.return_value = "hi boss"
        result = {}
        with patch.dict(sys.modules, {"sounddevice": self.fake_sd}), \
             patch("zeno.ears.mic_enabled", return_value=True), \
             patch.object(ears, "_streaming_available", return_value=True), \
             patch.object(ears, "transcribe_file", return_value={"ok": True, "text": "hello there"}), \
             patch("zeno.voice.speak", return_value={"ok": True}) as speak:
            t = threading.Thread(
                target=lambda: result.update(ears.streaming_converse(brain, max_turns=1, timeout_s=15)),
                daemon=True)
            t.start()
            for _ in range(60):
                if _FakeStream.instances:
                    break
                time_sleep = __import__("time").sleep
                time_sleep(0.05)
            self.assertTrue(_FakeStream.instances)
            cb = _FakeStream.instances[0].callback
            speech = np.full((ears._STREAM_BLOCK, 1), 8000, dtype=np.int16)
            silence = np.zeros((ears._STREAM_BLOCK, 1), dtype=np.int16)
            for _ in range(20):
                cb(speech, ears._STREAM_BLOCK, None, None)
            for _ in range(25):
                cb(silence, ears._STREAM_BLOCK, None, None)
            t.join(timeout=10)
        self.assertEqual(result.get("turns"), 1)
        brain.handle.assert_called_once_with("hello there")
        speak.assert_called()


class VisionTests(unittest.TestCase):
    def test_watch_vision_motion_event_described(self):
        from PIL import Image

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            a = Path(td) / "a.jpg"
            b = Path(td) / "b.jpg"
            Image.new("RGB", (32, 32), (0, 0, 0)).save(a)
            Image.new("RGB", (32, 32), (255, 255, 255)).save(b)
            import itertools
            frames = itertools.cycle([{"ok": True, "path": str(a)}, {"ok": True, "path": str(b)}])
            with patch.object(perception, "capture_frame", side_effect=lambda: next(frames)), \
                 patch("zeno.providers.router.call_brain",
                       return_value={"content": "the scene changed"}) as call:
                r = perception.watch_vision(seconds=1, interval_s=0.01, describe=True)
            self.assertTrue(r["ok"], r)
            self.assertGreaterEqual(r["event_count"], 1)
            self.assertIn("scene changed", r["events"][0]["description"])
            call.assert_called()

    def test_gesture_without_mediapipe_is_honest(self):
        with patch.dict(sys.modules, {"mediapipe": None}), patch.object(perception, "_camera_frame") as camera:
            r = perception.gesture_check()
            self.assertFalse(r["ok"])
            self.assertIn("mediapipe", r["detail"])
            camera.assert_not_called()

    def test_anticipatory_context(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            memory = Memory(Path(td) / "c.db")
            for _ in range(3):
                memory.audit("boss", "cmd:briefing", "briefing")
            ctx = perception.anticipatory_context(memory)
            memory.close()
        self.assertEqual(ctx["top_commands"][0]["command"], "briefing")


class SkillDiscoveryHealTests(unittest.TestCase):
    def test_plan_excludes_matching_unexecuted_skill_drafts(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            root = Path(td)
            with patch.object(skills_mod, "SKILLS_DIR", root / "skills"), \
                 patch.object(skills_mod, "REGISTRY_FILE", root / "skills" / "registry.json"):
                skills_mod.forge_skill("Greeter", "greets loudly with a welcome message",
                                       generate=lambda n, d: "def run(q):\n    return 'hi'\n")
                plan = build_plan("a welcome message for guests")
            commands = [t["command"] or "" for t in plan]
        self.assertFalse(any(c.startswith("skill run greeter") for c in commands), commands)

    def test_heal_sentry_records_thread_exceptions(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            memory = Memory(Path(td) / "h.db")
            brain = Mock(memory=memory)
            prev_thread = threading.excepthook
            try:
                r = install_sentry(brain)
                self.assertTrue(r["ok"])
                args = types.SimpleNamespace(exc_type=ValueError, exc_value=ValueError("boom"),
                                             exc_traceback=None, thread=threading.current_thread())
                threading.excepthook(args)
            finally:
                uninstall_sentry()
            rows = [x for x in memory.recent_audit(limit=10) if x["actor"] == "heal"]
            memory.close()
        self.assertTrue(any("boom" in x["detail"] for x in rows))
        self.assertIs(threading.excepthook, prev_thread)


class CircuitDepthTests(unittest.TestCase):
    def test_svg_and_flash_instructions(self):
        r = advise("DHT11 to Arduino Uno")
        self.assertIn("<svg", r["diagram_svg"])
        self.assertIn("dht11.DATA", r["diagram_svg"])
        self.assertIn("arduino-cli", r["flash"])


class PdfToolsTests(unittest.TestCase):
    @unittest.skipUnless(importlib.util.find_spec("pypdf"), "pypdf optional")
    @unittest.skipUnless(importlib.util.find_spec("reportlab"), "reportlab optional")
    def test_merge_and_extract(self):
        from zeno import office

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            with patch.object(office, "OFFICE_DIR", Path(td)):
                a = office.make_pdf("One", ["alpha page"])
                b = office.make_pdf("Two", ["beta page"])
                merged = office.merge_pdfs([a["path"], b["path"]], "both")
                self.assertTrue(merged["ok"], merged)
                self.assertEqual(merged["pages"], 2)
                text = office.extract_pdf_text(merged["path"])
                self.assertIn("alpha", text["text"])


class IntegrationDepthTests(unittest.TestCase):
    def test_spotify_queue_volume_devices(self):
        from zeno import spotify

        cfg = {"access_token": "tok", "client_id": "", "client_secret": ""}
        dev_resp = Mock(status_code=200)
        dev_resp.json.return_value = {"devices": [{"name": "PC", "type": "Computer"}]}
        req_resp = Mock(status_code=204)
        with patch.object(spotify, "_cfg", return_value=cfg), \
             patch("zeno.spotify.requests.request", return_value=req_resp) as req, \
             patch("zeno.spotify.requests.get", return_value=dev_resp):
            self.assertTrue(spotify.queue_track("spotify:track:1")["ok"])
            self.assertTrue(spotify.set_volume(40)["ok"])
            devices = spotify.player_devices()
        self.assertEqual(devices["devices"][0]["name"], "PC")
        self.assertGreaterEqual(req.call_count, 2)

    def test_gmail_inbox(self):
        from zeno import gmail

        class FakeIMAP:
            def login(self, u, p):
                return ("OK", [])

            def select(self, box, readonly=False):
                return ("OK", [b"2"])

            def search(self, charset, criterion):
                return ("OK", [b"1 2"])

            def fetch(self, mid, query):
                body = b"Subject: Hello\r\nFrom: a@x.test\r\nDate: today\r\n\r\n"
                return ("OK", [(b"1 (BODY[])", body)])

            def logout(self):
                return ("OK", [])

        with patch.object(gmail, "_cfg", return_value={"host": "imap.test", "user": "u", "password": "p"}), \
             patch.object(gmail.imaplib, "IMAP4_SSL", return_value=FakeIMAP()):
            r = gmail.inbox(limit=2)
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["messages"][0]["subject"], "Hello")

    def test_image_pollinations(self):
        from zeno import imaging

        resp = Mock(status_code=200)
        resp.headers = {"Content-Type": "image/jpeg"}
        resp.content = b"\xff\xd8fakejpeg"
        resp.raise_for_status.return_value = None
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td, \
             patch.object(imaging, "IMAGES_DIR", Path(td)), \
             patch.object(imaging, "resolve_key", return_value=""), \
             patch("zeno.imaging.requests.get", return_value=resp):
            r = imaging.generate_image("a red kite")
            exists = Path(r["path"]).exists()
        self.assertTrue(r["ok"], r)
        self.assertTrue(exists)

    def test_meta_dm_list(self):
        from zeno import meta_dm

        resp = Mock(status_code=200)
        resp.json.return_value = {"data": [
            {"id": "t1", "updated_time": "2026-12-13",
             "participants": {"data": [{"username": "friend"}]}}]}
        with patch.object(meta_dm, "_cfg", return_value=("tok", "123")), \
             patch("zeno.meta_dm.requests.get", side_effect=[
                 Mock(status_code=200, json=lambda: {"id":"777", "instagram_business_account":{"id":"123"}}),
                 resp]):
            r = meta_dm.list_conversations()
        self.assertTrue(r["ok"])
        self.assertEqual(r["conversations"][0]["participants"], ["friend"])

    def test_shop_search_filters_budget(self):
        rows = [{"title": "Widget A", "url": "https://x.test/a"},
                {"title": "Widget B", "url": "https://x.test/b"}]
        prices = {"https://x.test/a": 30.0, "https://x.test/b": 5.0}
        with patch.object(commerce2, "scout", return_value=rows), \
             patch.object(commerce2, "competitor_price",
                          side_effect=lambda u: {"title": u, "url": u, "price": prices[u]}):
            r = commerce2.shop_search("widget", max_price=10)
        self.assertEqual([x["price"] for x in r["results"]], [5.0])

    def test_reverse_triage(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            p = Path(td) / "app.exe"
            p.write_bytes(b"MZ" + b"\x00" * 60 + b"hello secret strings here")
            r = devtools.reverse_triage(str(p))
        self.assertIn("PE", r["kind"])
        self.assertTrue(any("hello secret" in s for s in r["strings_sample"]))

    def test_tuya_set_with_fake_tinytuya(self):
        from zeno import smarthome

        fake = types.ModuleType("tinytuya")
        calls = {}

        class FakeDevice:
            def __init__(self, did, ip, key):
                calls["id"] = did

            def set_status(self, on):
                calls["on"] = on
                return {"dps": {"1": on}}

        fake.Device = FakeDevice
        with patch.dict(sys.modules, {"tinytuya": fake}), \
             patch.object(smarthome, "tuya_devices",
                          return_value=[{"id": "dev1", "key": "k", "ip": "1.2.3.4"}]):
            r = smarthome.tuya_set("dev1", True)
            with patch.object(FakeDevice, "set_status", return_value={"Error": "offline", "Err": "901"}):
                failed = smarthome.tuya_set("dev1", True)
        self.assertTrue(r["ok"], r)
        self.assertFalse(failed["ok"])
        self.assertEqual(calls, {"id": "dev1", "on": True})

    def test_phone_call_state_and_answer(self):
        from zeno import phone

        with patch.object(phone, "_adb", return_value=(0, "mCallState=2 ringing")) as adb:
            r = phone.call_state()
        self.assertTrue(r["ringing"])
        with patch.object(phone, "_adb", return_value=(0, "")):
            self.assertTrue(phone.answer_call()["ok"])
            self.assertTrue(phone.reject_call()["ok"])


class UndoAndTilesTests(unittest.TestCase):
    def test_trash_then_undo_restores(self):
        import zeno.workstation as ws

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            root = Path(td)
            target = root / "keep.txt"
            target.write_text("precious", encoding="utf-8")
            with patch.object(ws, "DATA_DIR", root / "data"), \
                 patch.object(ws, "UNDO_FILE", root / "data" / "undo.json"):
                self.assertTrue(move_to_trash(str(target))["ok"])
                self.assertFalse(target.exists())
                self.assertTrue(undo_last()["ok"])
                self.assertTrue(target.exists())

    def test_arrange_unknown_preset(self):
        from zeno.hands import arrange_windows

        self.assertFalse(arrange_windows("bogus")["ok"])


class McpFilesServerTests(unittest.TestCase):
    def test_bundled_files_server(self):
        from zeno import mcp_client

        settings = {"mcp_servers": [{"name": "files", "command": sys.executable,
                                     "args": ["-m", "zeno.mcp_files_server"]}]}
        with patch.object(mcp_client, "load_settings", return_value=settings):
            tools = mcp_client.with_server("files", lambda c: c.list_tools())
            read = mcp_client.with_server(
                "files", lambda c: c.call_tool("read_file", {"path": "README.md"}))
            escape = mcp_client.with_server(
                "files", lambda c: c.call_tool("read_file", {"path": "../outside.txt"}))
        self.assertTrue(tools["ok"], tools)
        names = [t["name"] for t in tools["result"]]
        self.assertIn("read_file", names)
        text = read["result"]["content"][0]["text"]
        self.assertIn("ZENO", text)
        self.assertIn("error", escape["result"]["content"][0]["text"])


if __name__ == "__main__":
    unittest.main()
