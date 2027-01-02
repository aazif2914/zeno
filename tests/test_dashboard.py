"""HTTP regressions for dashboard execution, failures and local UI delivery."""
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from zeno.dashboard import serve_async
from zeno.memory import Memory


class DashboardHTTPTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.memory = Memory(Path(self.temp.name) / "dashboard.db")
        self.brain = Mock(memory=self.memory)
        self.brain.handle.return_value = "Action executed"
        self.server = serve_async(self.brain, port=0)
        self.base = f"http://127.0.0.1:{self.server.server_port}"
        page = urlopen(self.base + "/", timeout=5).read().decode()
        self.token = re.search(r'name="zeno-token" content="([0-9a-f]+)"', page).group(1)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.memory.close()
        self.temp.cleanup()

    def request(self, path, body=None, raw=None, token=None):
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        headers = {"Content-Type": "application/json"}
        if token is True or (token is None and data is not None):
            headers["X-Zeno-Token"] = self.token
        request = Request(self.base + path, data=data, headers=headers)
        try:
            response = urlopen(request, timeout=5)
        except HTTPError as error:
            response = error
        with response:
            return response.status, response.headers, response.read()

    def test_local_preparation_status_and_control(self):
        from zeno import config
        from zeno.providers import local_start
        with patch.object(config,"CONFIG_DIR",Path(self.temp.name)), \
             patch.object(local_start.startup,"schedule") as schedule, \
             patch("zeno.providers.ollama.status",return_value={"ready":False,"preparation":"loading"}):
            self.assertEqual(self.request("/api/local-models/status")[0],401)
            self.assertEqual(json.loads(self.request("/api/local-models/status",token=True)[2])["preparation"],"loading")
            self.assertEqual(self.request("/api/zeno-mode",{"mode":"instant"})[0],200)
            schedule.assert_called_with("qwen3.5:0.8b",fallback=True)
            self.assertEqual(self.request("/api/system-console/settings",{"warm_fallback":False})[0],200)
            schedule.assert_called_with(None,fallback=False)
            self.assertFalse(config.interaction_settings()["warm_fallback"])
            self.assertEqual(self.request("/api/zeno-mode",{"mode":"local"})[0],200)
            schedule.assert_called_with("qwen3.5:0.8b",fallback=False)

    def test_duplicate_chat_not_executed_or_spoken_twice(self):
        self.brain.voice_on = False
        body = {"text": "check my inbox", "request_id": "a" * 32}
        self.assertEqual(self.request("/api/chat", body)[0], 200)
        self.assertEqual(self.request("/api/chat", body)[0], 409)
        self.brain.handle.assert_called_once()
        body["request_id"] = "b" * 32
        self.assertEqual(self.request("/api/chat", body)[0], 200)
        self.assertEqual(self.brain.handle.call_count, 2)

    def test_cloud_gpu_slot_contract(self):
        from zeno import config
        from zeno.providers.direct import clear_gpu_cache
        with patch.object(config,"CONFIG_DIR",Path(self.temp.name)), patch.object(config,"load_settings",return_value={}):
            for slot,provider in [("gpu_primary","custom"),("gpu_worker","gpu_worker")]:
                token = "secret-fixture-" + slot
                fields=dict(provider=provider,slot=slot,base_url="https://demo.test/v1",model="fixture",key=token)
                code,_,body = self.request("/api/keys", fields)
                self.assertEqual(code,200,body)
                self.assertNotIn(token.encode(),body)
                code,_,body = self.request("/api/keys",token=True)
                self.assertEqual(json.loads(body)[slot]["model"],"fixture")
                self.assertNotIn(token.encode(),body)
                with patch("zeno.providers.direct.probe_gpu_endpoint",return_value={"ok":True,"mode":"llm"}):
                    code,_,body = self.request("/api/gpu/health?slot="+slot,token=True)
                    self.assertTrue(json.loads(body)["health"]["ok"])
                fields.update(key="",base_url="",model="")
                self.assertEqual(self.request("/api/keys", fields)[0],200)
                self.assertEqual(config.gpu_endpoint(slot)["base_url"],"")
                clear_gpu_cache(slot)
            for notebook in ["ZenO_Kaggle_2xT4_Flagship","ZenO_Colab_GPU_Server","ZenO_Colab_Media_Worker"]:
                code,_,body = self.request("/api/gpu/notebook?name="+notebook+".ipynb",token=True)
                self.assertEqual(code,200)
                self.assertTrue(json.loads(body)["cells"])
            self.assertEqual(self.request("/api/gpu/notebook?name=../config.json",token=True)[0],404)

    def test_gpu_job_merge(self):
        with patch("zeno.media_jobs.recent_jobs",return_value=[{"id":"media"}]), patch("zeno.video_build.recent_jobs",return_value=[{"id":"video"}]):
            for path in ("/api/jobs","/api/content/jobs","/api/events?once=1&token="+self.token):
                code, _, body = self.request(path,token=True)
                self.assertEqual(code,200)
                self.assertIn(b'"media"',body)
                self.assertIn(b'"video"',body)

    def test_space_cleaner_scan_and_exact_delete_with_change_check(self):
        import os
        import time

        from zeno import workstation

        junk = Path(self.temp.name) / "junk.bin"
        junk.write_bytes(b"x" * 1_100_000)
        old = time.time() - 20 * 86400
        os.utime(junk, (old, old))
        with patch("zeno.space_cleaner.default_roots",
                   return_value=[Path(self.temp.name)]), \
                patch.object(workstation, "DATA_DIR", Path(self.temp.name)), \
                patch.object(workstation, "UNDO_FILE", Path(self.temp.name) / "undo.json"):
            status, _, body = self.request("/api/studio/space-cleaner", token=True)
            self.assertEqual(status, 200)
            files = json.loads(body)["files"]
            self.assertEqual([f["path"] for f in files], [str(junk)])

            # Changed since scan -> skipped, file survives.
            junk.write_bytes(b"changed content with different size")
            status, _, body = self.request(
                "/api/studio/space-cleaner/delete",
                {"paths": [str(junk)], "sizes": {str(junk): 1_100_000}})
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(body)["deleted"], 0)
            self.assertTrue(junk.exists())

            # Exact approved list + unchanged size -> trashed (undoable).
            junk.write_bytes(b"x" * 1_100_000)
            status, _, body = self.request(
                "/api/studio/space-cleaner/delete",
                {"paths": [str(junk)], "sizes": {str(junk): 1_100_000}})
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(body)["deleted"], 1)
            self.assertFalse(junk.exists())

    def test_approval_runs_brain_and_not_just_decision_flag(self):
        status, _, body = self.request("/api/approve", {"id": 42})
        self.assertEqual(status, 200)
        self.brain.handle.assert_called_once_with("approve 42")
        self.assertEqual(json.loads(body)["reply"], "Action executed")

    def test_devices_services_audio_and_circuit_shapes(self):
        with patch("zeno.smarthome.list_entities", return_value={"ok": True, "entities": [{"entity_id": "light.kitchen", "state": "on"}]}), \
             patch("zeno.smarthome.home_status", return_value={"configured": True, "detail": "ok"}), \
             patch("zeno.smarthome.tuya_devices", return_value=[{"id": "dev1"}]), \
             patch("zeno.phone.adb_path", return_value="adb"), \
             patch("zeno.phone._adb", return_value=(0, "List of devices attached\nabc\tdevice\n")), \
             patch("zeno.spotify.spotify_status", return_value={"configured": True, "detail": "ok"}), \
             patch("zeno.discord_bot.discord_status", return_value={"configured": False, "installed": False}), \
             patch("zeno.broker.broker_status", return_value={"configured": False, "environment": "paper"}), \
             patch("zeno.gmail.gmail_status", return_value={"configured": False, "detail": "off"}):
            status, _, body = self.request("/api/devices")
            self.assertEqual(status, 200)
            devices = json.loads(body)
            self.assertEqual(devices["smart_home"]["entities"][0]["entity_id"], "light.kitchen")
            self.assertEqual(devices["phone"]["devices"][0]["serial"], "abc")
            status, _, body = self.request("/api/services/status")
            self.assertIn("spotify", json.loads(body))
        status, _, body = self.request("/api/audio/devices")
        self.assertEqual(status, 200)
        self.assertIn("inputs", json.loads(body))
        status, _, body = self.request("/api/circuit?q=DHT11%20to%20Arduino%20Uno")
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)["ok"])

    def test_service_test_and_autonomy_endpoints(self):
        import zeno.config as cfg

        with patch("zeno.spotify.spotify_status", return_value={"configured": True}), \
             patch("zeno.spotify.search_tracks",
                   return_value={"ok": True, "tracks": [{"name": "Song"}]}):
            status, _, body = self.request("/api/services/test", {"service": "spotify"})
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(body)["state"], "Connected")
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            with patch.object(cfg, "CONFIG_DIR", Path(td)):
                status, _, body = self.request("/api/autonomy/set", {"action": "publish", "mode": "approval"})
                self.assertEqual(json.loads(body)["autonomy"]["publish"], "approval")
                status, _, body = self.request("/api/audio/settings",
                                               {"input_device": "Mic A", "output_device": "Spk B"})
                self.assertEqual(json.loads(body)["audio"]["input_device"], "Mic A")

    def test_connection_forms_save_secrets_without_returning_them(self):
        import zeno.config as cfg

        with patch.object(cfg, "CONFIG_DIR", Path(self.temp.name)), \
             patch("zeno.service_setup._results", {}), \
             patch("zeno.meta_api._get", return_value={"id": "17840123456", "username": "fixture"}) as profile:
            cfg._write_settings({"discord": {"owner_ids": ["123456789012345678"], "legacy": True}})
            self.assertEqual(self.request("/api/services/setup?service=discord", token=False)[0], 401)
            status, _, body = self.request("/api/services/setup", {
                "service": "discord", "fields": {"token": "fixture-discord-secret"},
            })
            self.assertEqual(status, 200)
            self.assertNotIn(b"fixture-discord-secret", body)
            status, _, body = self.request("/api/services/setup?service=discord", token=True)
            self.assertEqual(status, 200)
            self.assertTrue(json.loads(body)["fields"]["token"]["saved"])
            self.assertNotIn(b"fixture-discord-secret", body)
            self.assertTrue(cfg.load_settings()["discord"]["legacy"])
            status, _, _ = self.request("/api/services/setup", {
                "service": "discord", "fields": {"owner_ids": "bad id"},
            })
            self.assertEqual(status, 400)
            self.assertEqual(cfg.load_settings()["discord"]["owner_ids"], ["123456789012345678"])
            status, _, body = self.request("/api/services/setup", {"service": "discord", "clear": True})
            self.assertEqual(status, 200)
            self.assertNotIn(b"fixture-discord-secret", body)
            self.assertTrue(cfg.load_settings()["discord"]["legacy"])
            self.assertNotIn("token", cfg.load_settings()["discord"])

            status, _, body = self.request("/api/services/setup", {
                "service": "instagram", "fields": {"token": "fixture-meta-secret", "ig_user_id": "17840123456"},
            })
            self.assertEqual(status, 200)
            self.assertNotIn(b"fixture-meta-secret", body)
            self.assertEqual(cfg.resolve_key("meta"), "fixture-meta-secret")
            status, _, body = self.request("/api/services/test", {"service": "instagram"})
            self.assertEqual(json.loads(body)["state"], "Connected")
            profile.assert_called_once_with("/17840123456", {"fields": "id,username"})

    def test_companion_and_model_settings_endpoints(self):
        import zeno.config as cfg

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            with patch.object(cfg, "CONFIG_DIR", Path(td)):
                status, _, body = self.request("/api/companion")
                self.assertEqual(status, 200)
                data = json.loads(body)
                self.assertIn("settings", data)
                self.assertIn("streaming", data)
                self.assertFalse(data["settings"]["always_listening"])
                status, _, body = self.request("/api/companion/set", {
                    "always_listening": False, "voice_replies": False,
                    "followup_seconds": 20,
                })
                self.assertEqual(status, 200)
                saved = json.loads(body)["settings"]
                self.assertFalse(saved["always_listening"])
                self.assertFalse(saved["voice_replies"])
                self.assertEqual(saved["followup_seconds"], 20)
                status, _, body = self.request("/api/models/set", {
                    "model": "conduit/gpt-5.5",
                })
                self.assertEqual(status, 200)
                self.assertEqual(json.loads(body)["current"], "conduit/gpt-5.5")
                with patch("zeno.providers.opencode_service.list_models",
                           return_value=["conduit/gpt-5.5", "opencode/big-pickle"]):
                    status, _, body = self.request("/api/models")
                models = json.loads(body)
                self.assertEqual(models["current"], "conduit/gpt-5.5")
                self.assertIn("conduit/gpt-5.5", models["models"])
                self.assertEqual(models["source"], "opencode-desktop")

    def test_custom_endpoint_save_url_model_and_keep_key(self):
        import zeno.config as cfg

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            with patch.object(cfg, "CONFIG_DIR", Path(td)):
                status, _, body = self.request("/api/keys")
                self.assertEqual(status, 200)
                self.assertEqual(json.loads(body)["custom"], {"base_url": "", "model": ""})
                # Save endpoint: trailing slash trimmed, key masked in status.
                status, _, body = self.request("/api/keys", {
                    "provider": "custom", "key": "sk-test-9876",
                    "base_url": "https://api.example.com/v1/",
                    "model": "gpt-4o-mini",
                })
                self.assertEqual(status, 200)
                data = json.loads(body)
                self.assertEqual(data["custom"]["base_url"], "https://api.example.com/v1")
                self.assertEqual(data["custom"]["model"], "gpt-4o-mini")
                self.assertEqual(data["status"]["custom"], "•••9876")
                self.assertEqual(cfg.custom_endpoint()["base_url"], "https://api.example.com/v1")
                self.assertEqual(cfg.resolve_key("custom"), "sk-test-9876")
                # Editing URL/model with an empty key keeps the saved key.
                status, _, body = self.request("/api/keys", {
                    "provider": "custom", "key": "",
                    "base_url": "https://other.example.com/v2", "model": "m2",
                })
                self.assertEqual(status, 200)
                self.assertEqual(cfg.resolve_key("custom"), "sk-test-9876")
                self.assertEqual(json.loads(body)["custom"]["base_url"],
                                 "https://other.example.com/v2")
                # Invalid scheme is a clear 400, and nothing bogus is stored.
                status, _, body = self.request("/api/keys", {
                    "provider": "custom", "key": "",
                    "base_url": "ftp://bad.example.com", "model": "m2",
                })
                self.assertEqual(status, 400)
                self.assertIn("Base URL", body.decode())
                self.assertEqual(cfg.custom_endpoint()["base_url"],
                                 "https://other.example.com/v2")

    def test_screen_endpoints(self):
        import zeno.config as cfg

        fake_status = {"watching": True, "ocr_available": True,
                       "last_text": "Editing a document", "last_at": 1.0,
                       "last_title": "notes.txt", "via": "ocr-watch", "error": ""}
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            with patch.object(cfg, "CONFIG_DIR", Path(td)):
                with patch("zeno.screen.watch_status", return_value=fake_status):
                    status, _, body = self.request("/api/screen/status")
                    self.assertEqual(status, 200)
                    self.assertTrue(json.loads(body)["watching"])
                with patch("zeno.screen.start_watch", return_value=fake_status) as start:
                    status, _, body = self.request("/api/screen/watch", {"enabled": True})
                    self.assertEqual(status, 200)
                    self.assertTrue(json.loads(body)["watching"])
                    start.assert_called_once()
                status, _, _ = self.request("/api/screen/watch", {"enabled": "yes"})
                self.assertEqual(status, 400)
                with patch("zeno.screen.describe_screen",
                           return_value={"text": "A video page.", "via": "service-session"}):
                    status, _, body = self.request("/api/screen/look", {})
                    self.assertEqual(status, 200)
                    data = json.loads(body)
                    self.assertTrue(data["ok"])
                    self.assertIn("video page", data["text"])

    def test_mutation_without_token_is_rejected(self):
        status, _, body = self.request("/api/chat", {"text": "briefing"}, token=False)
        self.assertEqual(status, 401)
        self.assertIn("error", json.loads(body))
        self.brain.handle.assert_not_called()

    def test_bad_json_and_invalid_approval_do_not_execute(self):
        for raw in (b"{broken", b"[]", b'{"id":"nope"}', b'{"id":0}'):
            status, _, body = self.request("/api/approve", raw=raw)
            self.assertEqual(status, 400)
            self.assertIn("error", json.loads(body))
        self.brain.handle.assert_not_called()

    def test_execution_error_is_json_not_disconnected_request(self):
        self.brain.handle.side_effect = RuntimeError("private implementation detail")
        status, _, body = self.request("/api/chat", {"text": "briefing"})
        self.assertEqual(status, 500)
        self.assertIn("error", json.loads(body))
        self.assertNotIn(b"private implementation", body)

    def test_purge_without_scope_cannot_delete_all_memory(self):
        self.memory.remember("Keep this useful fact", source="test")
        status, _, _ = self.request("/api/privacy/purge", {})
        self.assertEqual(status, 400)
        self.assertEqual(self.memory.fact_count(), 1)

    def test_local_assets_delivered_and_arbitrary_paths_rejected(self):
        status, _, body = self.request("/")
        self.assertEqual(status, 200)
        self.assertNotIn(b"__ZENO_SCRIPT__", body)
        for path in ("/assets/fonts/dm-sans.woff2", "/assets/fonts/newsreader.woff2"):
            status, headers, font = self.request(path)
            self.assertEqual((status, headers.get_content_type(), font[:4]), (200, "font/woff2", b"wOF2"))
        for path in ("/assets/../config/keys.json", "/config/keys.json", "/assets/fonts/../../zeno.db"):
            self.assertEqual(self.request(path)[0], 404)

    def test_failed_provider_checks_still_return_report(self):
        with patch("zeno.dashboard.test_keys", return_value=(False, "Gemini: unavailable")):
            status, _, body = self.request("/api/keys/test")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"ok": False, "report": "Gemini: unavailable"})

    def test_mic_status_reports_engine_and_hotkey(self):
        with patch("zeno.ears._asr_engine", return_value="windows-sapi-reco"), \
             patch("zeno.ears.audio_capabilities", return_value={"windows-sapi-reco": True, "vosk": False, "ffmpeg": False}), \
             patch("zeno.ears.hotkey_status", return_value={"active": False, "available": True, "combo": "ctrl+space"}):
            status, _, body = self.request("/api/mic/status")
        self.assertEqual(status, 200)
        payload = json.loads(body)
        self.assertTrue(payload["backend_listen"])
        self.assertEqual(payload["engine"], "windows-sapi-reco")
        self.assertTrue(payload["hotkey"]["available"])

    def test_mic_off_persists_and_blocks_voice_studio_and_wake(self):
        from zeno import config, ears

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td, \
             patch.object(config, "CONFIG_DIR", Path(td)), \
             patch.object(ears, "_capture_turn") as capture:
            status, _, body = self.request("/api/mic/set", {"enabled": False})
            self.assertEqual(status, 200)
            self.assertFalse(config.companion_settings()["mic_enabled"])
            status, _, body = self.request("/api/listen", {"execute": False})
            self.assertEqual(status, 503)
            self.assertIn("off", json.loads(body)["error"])
            self.assertFalse(ears.start_wake_service(self.brain)["ok"])
            capture.assert_not_called()

    def test_autostart_disable_reports_success_when_already_off(self):
        from zeno import config
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td, \
             patch.object(config, "CONFIG_DIR", Path(td)), \
             patch("zeno.autostart.autostart_path", return_value=Path(td) / "ZENO.bat"):
            status, _, body = self.request("/api/autostart/set", {"enabled": False})
            self.assertEqual(status, 200)
            self.assertFalse(json.loads(body)["status"]["registered"])

    def test_system_listen_executes_heard_speech_through_brain(self):
        from zeno.ears import _mic_epoch
        heard = {"ok": True, "text": "system status", "engine": "windows-sapi-reco", "epoch": _mic_epoch}
        with patch("zeno.ears.mic_enabled", return_value=True), \
             patch("zeno.ears.listen_once", return_value=heard) as listen:
            status, _, body = self.request("/api/listen", {"timeout_s": 10, "execute": True})
        self.assertEqual(status, 200)
        listen.assert_called_once_with(timeout_s=10)
        self.brain.handle.assert_called_once_with("system status")
        payload = json.loads(body)
        self.assertEqual((payload["text"], payload["reply"]), ("system status", "Action executed"))
        saved = self.memory.recent_turns()
        self.assertEqual((saved[0]["channel"], saved[0]["text"]), ("voice", "system status"))

    def test_conversation_requires_token_and_clears_separately_from_facts(self):
        self.memory.remember("My preferred color is teal")
        self.request("/api/chat", {"text": "hello"})
        self.assertEqual(self.request("/api/conversation")[0], 401)
        request = Request(self.base + "/api/conversation", headers={"X-Zeno-Token": self.token})
        with urlopen(request, timeout=5) as response:
            self.assertEqual(json.load(response)["turns"][0]["text"], "hello")
        self.assertEqual(json.loads(self.request("/api/conversation/clear", {})[2]), {"deleted": 1})
        self.assertEqual(self.memory.fact_count(), 1)

    def test_named_conversation_persists_approval_decision_and_is_searchable(self):
        from zeno.actions import ActionResult

        headers = {"X-Zeno-Token": self.token}

        def read(path):
            with urlopen(Request(self.base + path, headers=headers), timeout=5) as response:
                return json.load(response)

        self.assertEqual(self.request("/api/threads")[0], 401)
        status, _, body = self.request("/api/threads/new", {})
        self.assertEqual(status, 201)
        thread_id = json.loads(body)["thread"]["id"]
        _, approval = self.memory.request_action("iot_action", "Turn on test light")
        self.brain.handle.return_value = ActionResult("Approve the lamp change.", "waiting_approval", approval)
        self.assertEqual(self.request("/api/chat", {"thread_id": thread_id, "text": "Change the lamp"})[0], 200)
        self.assertEqual(read("/api/conversation")["turns"], [])
        self.assertEqual(read(f"/api/conversation?thread={thread_id}")["turns"][0]["status"], "waiting_approval")
        self.assertTrue(self.memory.decide(approval, False))
        turn = read(f"/api/conversation?thread={thread_id}")["turns"][0]
        self.assertEqual(turn["status"], "denied")
        self.assertEqual(turn["action_output"], "Approval denied.")
        _, _, body = self.request("/api/threads/update", {"id": thread_id, "title": "Lighting", "pinned": True})
        self.assertEqual(json.loads(body)["thread"]["pinned"], 1)
        self.assertEqual(read("/api/threads?q=lamp")["threads"][0]["title"], "Lighting")
        self.assertEqual(self.request("/api/threads/delete", {"id": thread_id})[0], 200)
        self.assertEqual(self.request("/api/chat", {"thread_id": thread_id, "text": "Later"})[0], 404)
        self.assertEqual(self.request("/api/chat", {
            "text": "Read this", "attachments": [{"name": "../private.txt", "text": "Bad path"}],
        })[0], 400)
    def test_system_listen_without_speech_is_json_503(self):
        silent = {"ok": False, "text": "", "engine": "windows-sapi-reco", "detail": "no speech recognized"}
        with patch("zeno.ears.listen_once", return_value=silent):
            status, _, body = self.request("/api/listen", {"execute": True})
        self.assertEqual(status, 503)
        self.assertIn("no speech recognized", json.loads(body)["error"])
        self.brain.handle.assert_not_called()

    def test_listen_rejects_non_boolean_execute(self):
        status, _, body = self.request("/api/listen", {"execute": "yes"})
        self.assertEqual(status, 400)
        self.assertIn("error", json.loads(body))
        self.brain.handle.assert_not_called()

    def test_hotkey_start_uses_brain_and_returns_status(self):
        with patch("zeno.ears.start_hotkey", return_value={"ok": True, "detail": "hotkey active: ctrl+space"}) as start:
            status, _, body = self.request("/api/hotkey/start", {"combo": "ctrl+space"})
        self.assertEqual(status, 200)
        start.assert_called_once()
        self.assertEqual(start.call_args.args[1], "ctrl+space")
        self.assertIn("hotkey active", json.loads(body)["detail"])

    def test_sensitive_read_endpoints_require_token(self):
        for path in ("/api/approvals", "/api/briefing", "/api/privacy", "/api/audit", "/api/system", "/api/insights"):
            self.assertEqual(self.request(path)[0], 401, path)
            with urlopen(Request(self.base + path, headers={"X-Zeno-Token": self.token}), timeout=5) as response:
                self.assertEqual(response.status, 200, path)

    def test_gesture_preview_requires_token_and_decodes_frames_locally(self):
        import base64
        from io import BytesIO

        from PIL import Image

        picture = BytesIO()
        Image.new("RGB", (32, 24)).save(picture, format="JPEG")
        payload = {"frame": base64.b64encode(picture.getvalue()).decode("ascii")}
        self.assertEqual(self.request("/api/gesture")[0], 401)
        self.assertEqual(self.request("/api/gesture/detect", payload, token=False)[0], 401)
        with patch("zeno.hand_tracking.detect", return_value={"hand": True, "x": .25, "y": .75}) as detector:
            code, _, body = self.request("/api/gesture/detect", payload)
            self.assertEqual(code, 200)
            self.assertEqual(json.loads(body), {"hand": True, "x": .25, "y": .75})
            self.assertEqual(detector.call_args.args[0].shape, (24, 32, 3))
            self.assertEqual(self.request("/api/gesture/detect", {"frame": "invalid!"})[0], 400)
            detector.assert_called_once()

    @unittest.skipUnless(sys.platform == "win32", "Windows battery status")
    def test_insights_reads_windows_battery_without_waiting_for_powershell(self):
        def report_power(pointer):
            status = pointer._obj
            status.ac_line = 1
            status.flag = 1 | 8
            status.percent = 83
            return 1

        reader = Mock(side_effect=report_power)
        with patch("ctypes.WinDLL", return_value=Mock(GetSystemPowerStatus=reader)), \
             patch("zeno.dashboard._revenue", return_value=[]), \
             patch("zeno.workstation.subprocess.run", side_effect=AssertionError("Unexpected battery subprocess")):
            status, _, body = self.request("/api/insights", token=True)
            reader.assert_called_once()
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["system"]["battery"], "7:83")

    def test_sse_events_endpoint_streams_state_with_token(self):
        self.assertEqual(self.request("/api/events?once=1")[0], 401)
        with urlopen(f"{self.base}/api/events?once=1&token={self.token}", timeout=5) as response:
            self.assertEqual(response.status, 200)
            self.assertIn("text/event-stream", response.headers.get("Content-Type", ""))
            payload = response.read().decode("utf-8")
        self.assertIn("event: state", payload)
        self.assertIn('"status":', payload)


if __name__ == "__main__":
    unittest.main()
