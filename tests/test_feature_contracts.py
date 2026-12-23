import json
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from zeno import automation, commerce2, config, learning, scheduler, screen, skills, video_build, workstation
from zeno.brain import Brain
from zeno.conversation import run_turn
from zeno.memory import Memory
from zeno.orchestrator import _execute_plan


class FeatureContracts(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.db = self.root / "app.db"
        self.memory = Memory(self.db)
        self.addCleanup(self.memory.close)
        self.brain = Brain(self.memory)
        self.brain.voice_on = False

    def test_legacy_auto_settings_require_a_new_opt_in(self):
        (self.root / "config.json").write_text(json.dumps({"autonomy": {"send": "auto"}}))
        with patch.object(config, "CONFIG_DIR", self.root):
            self.assertFalse(config.autonomy_allows("send"))
            config.set_autonomy("send", "auto")
            self.assertTrue(config.autonomy_allows("send"))
            self.assertFalse(config.autonomy_allows("unknown"))

    def test_linked_approval_failure_changes_the_workflow_and_runs_once(self):
        task = {"agent_id": "sales", "title": "Email fixture", "command": None, "kind": "approval",
                "approval_kind": "send_message", "payload": {"channel": "email", "to": "fixture@example.test"}}
        objective_id = self.memory.create_objective("Email fixture")
        task_id = self.memory.create_objective_task(objective_id, "sales", "Email fixture", kind="approval")
        report = _execute_plan(self.brain, "Email fixture", [task], objective_id, {id(task): task_id})
        self.memory.refresh_objective(objective_id, report)
        pending = self.memory.pending_approvals()[0]["id"]
        self.assertEqual(self.memory.get_objective(objective_id)["status"], "waiting_approval")
        with patch("zeno.phone.send_email", return_value={"ok": False, "detail": "fixture offline"}) as send:
            self.assertEqual(self.brain.handle(f"approve {pending}").status, "failed")
            self.assertEqual(self.brain.handle(f"approve {pending}").status, "failed")
            send.assert_called_once()
        obj = self.memory.get_objective(objective_id)
        self.assertEqual(obj["status"], "failed")
        self.assertEqual(obj["tasks"][0]["status"], "failed")

    def test_workflow_blocks_later_commands_after_a_failure(self):
        from zeno.actions import ActionResult

        plan = [{"agent_id": "operator", "title": title, "command": title, "kind": "auto"}
                for title in ("Read source", "Use result")]
        objective = self.memory.create_objective("Example workflow")
        ids = {id(task): self.memory.create_objective_task(objective, "operator", task["title"]) for task in plan}
        with patch.object(self.brain, "handle", return_value=ActionResult("Input unavailable.", "failed")) as run:
            report = _execute_plan(self.brain, "Example workflow", plan, objective, ids)
        self.memory.refresh_objective(objective, report)
        run.assert_called_once_with("Read source")
        self.assertEqual(self.memory.get_objective(objective)["status"], "failed")
        self.assertEqual([row["status"] for row in self.memory.list_objective_tasks(objective)], ["failed", "blocked"])

    def test_second_brain_note_has_offline_evidence_and_refuses_archived_notes(self):
        from zeno.providers.base import ProviderError

        note = self.brain.second_brain.save("general", "Spring mockup", "The spring mockup uses copper trim.")
        prompt = f"Using my saved note #{note}, what trim did I choose?"
        with patch("zeno.brain.call_brain", side_effect=ProviderError("unavailable", "local fixture")) as model:
            turn = run_turn(self.brain, prompt, "text")
            self.assertEqual(turn["status"], "partial")
            self.assertIn("copper trim", turn["reply"])
            self.assertIn(f"Note #{note}", turn["reply"])
            model.reset_mock()
            entry = self.brain.second_brain.get(note)
            self.brain.second_brain.update(note, title=entry["title"], content=entry["content"],
                                           tags=entry["tags"], domain=entry["domain"], kind=entry["kind"],
                                           status="archived", version=entry["updated_at"])
            self.assertEqual(run_turn(self.brain, prompt, "text")["status"], "failed")
            model.assert_not_called()

    def test_site_directories_are_reserved_before_the_first_write(self):
        with patch.object(video_build, "DATA_DIR", self.root):
            first = video_build._unique_site_dir("Same title")
            second = video_build._unique_site_dir("Same title")
        self.assertNotEqual(first, second)
        self.assertTrue(first.is_dir() and second.is_dir())

    def test_pin_redaction_migrates_history_and_blocks_model_input(self):
        self.memory.conn.execute("INSERT INTO conversation(text,reply,channel,created_at) VALUES (?,?,?,?)",
                                 ("Hey Zeno, vault set fixture-pin", "PIN fixture-pin saved", "voice", time.time()))
        self.memory.conn.execute("INSERT INTO audit(actor,action,detail,created_at) VALUES (?,?,?,?)",
                                 ("boss", "cmd:vault", "vault unlock fixture-pin", time.time()))
        self.memory.conn.commit()
        reopened = Memory(self.db)
        self.addCleanup(reopened.close)
        with patch("zeno.brain.call_brain") as model:
            result = run_turn(Brain(reopened), "vault set another-fixture", "text")
            nested = run_turn(Brain(reopened), "schedule daily keys set gemini sample-key", "text")
            model.assert_not_called()
        self.assertEqual(result["text"], "")
        self.assertEqual((nested["text"], nested["status"]), ("", "failed"))
        self.assertNotIn("sample-key", str(reopened.recent_audit()))
        row = reopened.conn.execute("SELECT text, reply FROM conversation").fetchone()
        self.assertNotIn("fixture-pin", str(tuple(row)))
        self.assertNotIn("fixture-pin", str(reopened.recent_audit()))
        self.assertEqual(reopened.recent_turns(), [])

    def test_screen_capture_and_cloud_vision_are_independent_opt_ins(self):
        with patch.object(config, "CONFIG_DIR", self.root), \
             patch.object(screen, "grab_png", return_value=b"fixture"), \
             patch.object(screen, "ocr_text", return_value="Local text"), \
             patch.object(screen, "call_service") as vision:
            self.assertEqual(screen.describe_screen()["via"], "ocr")
            self.assertFalse(config.companion_settings()["screen_watch"])
            config.set_companion(screen_watch=True)
            self.assertTrue(config.companion_settings()["screen_watch"])
            self.assertEqual(screen.describe_screen()["via"], "ocr")
            vision.assert_not_called()

    def test_local_times_and_due_reminder_survive_reopening(self):
        automation.add_schedule(self.memory, "every morning at 8am briefing")
        automation.add_schedule(self.memory, "every morning at 11am briefing")
        automation.add_schedule(self.memory, "every morning Briefing for Zeno")
        self.assertEqual([j["local_time"] for j in self.memory.list_jobs()], ["08:00", "11:00", "08:00"])
        now = datetime(2027, 1, 2, 9).timestamp()
        self.assertEqual([j["local_time"] for j in self.memory.due_jobs(now)], ["08:00", "08:00"])
        reminder_file = self.root / "reminders.json"
        with patch.object(workstation, "REMINDERS_FILE", reminder_file), \
             patch.object(automation, "check_rules", return_value=[]), \
             patch.object(automation, "consolidation_due", return_value=False), \
             patch.object(automation, "morning_due", return_value=False):
            item = workstation.add_reminder("Stretch", 0)
            self.assertIn("Stretch", [r.get("reminder") for r in scheduler.tick(self.memory)])
            self.assertEqual(workstation.due_reminders()[0]["id"], item["id"])
            workstation.mark_reminders_done([item])
            self.assertEqual(workstation.due_reminders(), [])

    def test_phone_watcher_honors_per_run_limit(self):
        with patch("zeno.phone.relay_notifications", return_value={"ok": True}) as relay, \
             patch("zeno.scheduler.load_settings", return_value={"watch_caps": {"phone_per_run": 4}}):
            scheduler.run_watcher(self.memory, {"id": 1, "platform": "phone", "target": "fixture", "cap_per_run": 2})
            relay.assert_called_once_with(self.memory, limit=2)

    def test_metadata_only_is_retryable_and_notes_are_counted_once(self):
        url = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
        sentence = "This caption contains a complete example of a Zeno note."
        with patch.object(learning, "_yt_video_meta", return_value=("Fixture title", "")), \
             patch.object(learning, "_yt_transcript", side_effect=["", sentence]) as transcript:
            self.assertEqual(learning.learn_youtube_video(self.memory, url)["via"], "metadata")
            self.assertEqual(learning.learn_youtube_video(self.memory, url)["facts"], 1)
            self.assertEqual(learning.learn_youtube_video(self.memory, url)["facts"], 0)
            self.assertEqual(transcript.call_count, 2)

    def test_caption_fallback_reads_cues_instead_of_downloader_logs(self):
        def write_captions(*args, cwd, **kwargs):
            Path(cwd, "captions.en.vtt").write_text(
                "WEBVTT\n\n00:01.000 --> 00:02.000\nA <c>real</c> caption.\n",
                encoding="utf-8")

        with patch.dict(sys.modules, {"youtube_transcript_api": None}), \
             patch.object(learning.shutil, "which", return_value="yt-dlp"), \
             patch.object(learning.subprocess, "run") as download:
            download.return_value.stdout = "[youtube] Extracting URL and reporting progress"
            self.assertEqual(learning._yt_transcript("jNQXAC9IVRw"), "")
            download.side_effect = write_captions
            self.assertEqual(learning._yt_transcript("jNQXAC9IVRw"), "A real caption.")

    def test_missing_store_and_empty_skill_report_failure(self):
        with patch.object(commerce2, "woo_request", side_effect=OSError("fixture disconnected")):
            self.assertEqual(self.brain.handle("store suggestions").status, "failed")
        with patch.object(skills, "SKILLS_DIR", self.root / "skills"), \
             patch.object(skills, "REGISTRY_FILE", self.root / "skills" / "registry.json"):
            self.assertFalse(skills.forge_skill("example", "fixture example", lambda *_: "")["ok"])
            self.assertEqual(skills.list_skills(), [])

    def test_concurrent_content_jobs_keep_separate_results(self):
        released = threading.Event()
        artifact = self.root / "index.html"
        artifact.write_text("<html>Fixture</html>")

        def delayed(*args):
            released.wait(3)
            return {"ok": True, "detail": "Sampled frames"}

        with patch.object(video_build, "watch_and_learn", side_effect=delayed), \
             patch.object(video_build, "build_website", return_value={"ok": True, "path": str(artifact), "via": "template"}), \
             patch.object(workstation, "open_url", return_value={"ok": False}):
            video_id = video_build.start_watch_and_learn(self.brain, self.memory, "fixture")
            site_id = video_build.start_build_website(self.brain, self.memory, "fixture site")
            released.set()
            deadline = time.monotonic() + 4
            while any(video_build.last_job(job_id)["status"] == "running" for job_id in (video_id, site_id)):
                self.assertLess(time.monotonic(), deadline)
                time.sleep(.02)
            self.assertNotEqual(video_id, site_id)
            self.assertEqual(video_build.last_job(video_id)["status"], "done")
            self.assertEqual(video_build.last_job(site_id)["status"], "partial")
            self.assertFalse(video_build.last_job(site_id)["preview_opened"])

    def test_scheduler_audits_automation_errors_instead_of_swallowing(self):
        from zeno import automation

        with patch.object(automation, "check_rules", side_effect=RuntimeError("rule boom")):
            results = scheduler.tick(self.memory)
        self.assertTrue(any("rule boom" in str(item.get("automation_error", "")) for item in results))
        audit_rows = self.memory.recent_audit(limit=10)
        self.assertTrue(any(r["action"] == "automation_error" and "rule boom" in r["detail"] for r in audit_rows))

    def test_open_chrome_profile_and_known_app_route_to_workstation(self):
        state = {"profile": {"info_cache": {"Profile 2": {"name": "Abdul"}}}}
        user_data = self.root / "ChromeUserData"
        user_data.mkdir(parents=True, exist_ok=True)
        (user_data / "Local State").write_text(__import__("json").dumps(state), encoding="utf-8")
        with patch.object(workstation, "_chrome_user_data_dir", return_value=user_data), \
             patch.object(workstation, "_chrome_executable", return_value="chrome.exe"), \
             patch.object(workstation.subprocess, "Popen") as popen:
            reply = self.brain.handle("open chrome abdul profile")
        self.assertIn("Abdul", reply)
        popen.assert_called_once()
        self.assertIn("--profile-directory=Profile 2", popen.call_args.args[0])
        with patch.object(workstation, "open_app", return_value={"ok": True, "detail": "launched calc"}) as oa:
            self.assertIn("launched calc", self.brain.handle("open calculator"))
            oa.assert_called_once_with("calculator")
