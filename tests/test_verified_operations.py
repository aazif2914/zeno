import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from zeno import desktop_tasks, ears, voice


class Execution(unittest.TestCase):
    def test_guards(self):
        memory = Mock()
        memory.automation_paused.side_effect = [False, True, False]
        plan = dict(window="Sample", identity="test", rid="first", expires=time.time()+60,
                    steps=[["Prepare", "Ready"], ["Finish", "Completed"]])
        with patch.object(desktop_tasks, "_step", return_value=True) as step:
            self.assertEqual(desktop_tasks.execute(memory, plan).status, "partial")
            plan["expires"] = 0
            self.assertEqual(desktop_tasks.execute(memory, plan).status, "failed")
            step.assert_called_once_with("Sample", "Prepare", "Ready", "test", "first", "")

    def test_long_reply(self):
        text = ("Dr. Allen checked the invoice and confirmed the total of 1,200.50 dollars, "
                "and the team can now prepare the dispatch paperwork for Monday morning.")
        chunks = ears._spoken_sentences(text)
        self.assertEqual(" ".join(chunks), text)
        self.assertEqual(len(chunks), 2)
        self.assertTrue(chunks[0].endswith("dollars,"))

    def test_full_speech_queue_terminates(self):
        with tempfile.TemporaryDirectory() as directory:
            played = []
            def generate(line, profile, emit):
                path = Path(directory) / line
                path.touch()
                emit(path)
                return 1
            def play(path):
                time.sleep(.05)
                played.append(path.name)
                return True
            lines = list("12345")
            with patch.object(voice, "synthesize_stream", generate), patch.object(voice, "play_wav", play):
                task = threading.Thread(target=ears._speak_pipelined,
                    args=(lines, None, "natural", voice.playback_epoch()), daemon=True)
                task.start()
                task.join(3)
                self.assertFalse(task.is_alive())
                self.assertEqual(played, lines)
                self.assertFalse(list(Path(directory).iterdir()))


class Brief(unittest.TestCase):
    def setUp(self):
        from tests import test_personal_assistant as fixtures
        self.c = fixtures.PersonalAssistant("test_interactive")
        self.c.setUp()
        self.addCleanup(self.c.doCleanups)
        self.m = self.c.m

    def op(self, action, **body):
        from zeno.extensions import operate
        return operate(self.c.case.brain, dict(action="brief-"+action, **body))

    def test_focus_reopens_and_never_adds_an_account(self):
        from zeno import business_brief
        from zeno.memory import Memory
        self.op("save", at="08:00", sources=["mail.priority","woocommerce.processing"])
        self.op("run")
        self.assertEqual(self.c.ask("Put orders first in my business brief", channel="voice")["status"], "done")
        self.assertEqual(self.c.ask("Put Instagram first in my business brief")["status"], "clarify")
        other = Memory(self.m.db_path)
        self.addCleanup(other.close)
        self.assertIn("Processing orders", business_brief.answer(other).splitlines()[1])
        self.assertNotIn("instagram.threads", other.business_brief()[1]["sources"])
        self.assertFalse(self.m.recent_turns())

    def test_comparison_scope(self):
        from datetime import datetime
        from zeno import business_brief, app_roundup
        from zeno.mail_conversation import result
        self.op("save", at="08:00", sources=["mail.priority","woocommerce.processing"])
        answers = {"mail.priority": 2,"woocommerce.processing": 7}
        with patch.object(app_roundup, "_run", side_effect=lambda k:result("private",count=answers[k])):
            business_brief.run(self.m, now=datetime(2026,4,2,8))
            answers["mail.priority"]=5
            answers["woocommerce.processing"]=4
            business_brief.run(self.m, now=datetime(2026,4,3,8))
            turn=self.c.ask("What changed in my business brief?",channel="voice")
            self.assertIn("+3 vs 2026-04-02",turn["reply"])
            self.assertIn("-3 vs 2026-04-02",turn["reply"])
            self.assertNotIn("private", str(self.m.business_brief()))
            with patch.object(business_brief,"_scope",return_value="new account"):
                status=self.op("status")
                self.assertNotIn("results",status["schedule"])
                self.assertNotIn("scope",status["schedule"])
                self.assertIn("changed",status["message"])
                business_brief.run(self.m, now=datetime(2026,4,4,8))
                self.assertNotIn("previous",self.m.business_brief()[1])

    def test_failed_baseline_is_not_a_flat_trend(self):
        from datetime import datetime
        from zeno import business_brief, app_roundup
        from zeno.mail_conversation import result
        self.op("save", at="08:00", sources=["mail.priority"])
        with patch.object(app_roundup,"_run",side_effect=[TimeoutError(),result("private",count=1)]):
            self.assertEqual(business_brief.run(self.m,now=datetime(2026,1,1,8)),"failed")
            self.assertEqual(business_brief.run(self.m,now=datetime(2026,1,2,8)),"done")
        self.assertIn("no verified counts",business_brief.answer(self.m))

    def test_private_search_has_attribution_and_no_query_disclosure(self):
        from zeno import app_roundup
        from zeno.mail_conversation import result
        self.op("save", at="08:00", sources=["mail.priority","instagram.threads"])
        self.m.remember("Atlas review on Friday")
        def read(key):
            if key=="instagram.threads":
                raise TimeoutError("private error")
            return result("Messages\nAtlas invoice 17\nAtlasX invoice 34", count=2)
        with patch.object(app_roundup,"_run", side_effect=read) as checks:
            turn = self.c.ask("Find Atlas across my apps",channel="voice")
            self.assertNotIn("Atlas", str(checks.call_args_list))
        self.assertIn("Friday",turn["reply"])
        self.assertIn("Atlas invoice 17",turn["reply"])
        self.assertIn("Instagram",turn["reply"])
        self.assertNotIn("invoice 34",turn["reply"])
        self.assertNotIn("invoice 17",turn["spoken_reply"])
        self.assertNotIn("private error",str(turn))
        self.assertEqual(turn["status"],"partial")
        self.assertFalse(self.m.recent_turns())

    def test_schedule_and_restart(self):
        from datetime import datetime
        from zeno.business_brief import run
        from zeno.memory import Memory
        with self.assertRaises(ValueError):
            self.op("save", at="08:00", sources=["mail.send"])
        self.op("save", at="08:00", sources=["mail.priority","woocommerce.processing","instagram.threads"])
        self.assertIsNone(run(self.m, now=datetime(2026, 1, 2, 7, 59)))
        self.assertEqual(run(self.m, now=datetime(2026, 1, 2, 8)), "done")
        other = Memory(self.m.db_path)
        self.addCleanup(other.close)
        self.assertIsNone(run(other, now=datetime(2026, 1, 2, 9)))
        self.assertEqual(other.business_brief()[1]["results"]["woocommerce.processing"], 1)
        for channel in ("voice","dashboard"):
            reply = self.c.ask("show my business brief", channel=channel)
            self.assertEqual(reply["trace"]["operation"], "brief.read")
            self.assertNotIn("#17", reply["reply"])
        self.assertFalse(self.m.recent_turns())
        self.op("off")
        self.assertFalse(other.business_brief()[1])

    def test_paused_and_partial(self):
        from zeno import ecommerce, scheduler
        self.op("save", at="00:00", sources=["mail.priority","woocommerce.processing"])
        self.m.pause_automation(True)
        with self.assertRaises(ValueError):
            self.op("run")
        self.m.pause_automation(False)
        with patch.object(ecommerce, "woo_request", side_effect=TimeoutError("private")):
            self.assertIn({"business_brief":"partial"}, scheduler.tick(self.m))
        info = self.op("status")
        self.assertIsNone(info["schedule"]["results"]["woocommerce.processing"])
        self.assertNotIn("private", str(info))

    def test_owner_notice_reconnect_and_private_followup(self):
        from datetime import datetime
        from zeno import business_brief, app_roundup
        from zeno.connect.chat import make_thread_chat
        from zeno.mail_conversation import result
        from zeno.memory import Memory
        settings = dict(at="08:00",sources=["mail.priority"],alerts=True)
        with self.assertRaises(ValueError):
            self.op("save",**settings)
        gw = self.c.case.brain.connect_gateway = Mock()
        gw.tls = True
        gw.companion.owner="phone1"
        gw.registry.get.return_value={"tier":"dangerous"}
        gw.status.return_value={"online":["phone1"]}
        self.op("save",**settings)
        with patch.object(app_roundup,"_run",side_effect=[result("private",count=1),result("private",count=3)]):
            business_brief.run(self.m,now=datetime(2026,1,1,8))
            self.assertFalse(business_brief.notify(self.m,gw))
            business_brief.run(self.m,now=datetime(2026,1,2,8))
        gw.status.return_value={"online":["phone2"]}
        self.assertFalse(business_brief.notify(self.m,gw))
        gw.companion.owner="phone2"
        self.assertFalse(business_brief.notify(self.m,gw))
        gw.push.assert_not_called()
        gw.companion.owner="phone1"
        gw.status.return_value={"online":["phone1"]}
        other = Memory(self.m.db_path)
        self.addCleanup(other.close)
        gw.push.side_effect=[False,True]
        self.assertFalse(business_brief.notify(other,gw))
        self.assertTrue(business_brief.notify(other,gw))
        self.assertFalse(business_brief.notify(self.m,gw))
        self.assertEqual(gw.push.call_count,2)
        self.assertNotIn("private",str(gw.push.call_args))
        self.assertNotIn("recipient", str(self.op("status")))
        handler=make_thread_chat(self.m, None, owner_access=lambda d:d["id"]=="phone1")
        for name in ("phone1","phone2"):
            reply=handler(dict(id=name,tier="dangerous"), "What changed in my business brief?")
            self.assertEqual("+2 vs" in reply, name=="phone1")
        self.assertFalse(self.m.recent_turns())

    def test_owner_phone(self):
        from zeno.connect.chat import make_thread_chat
        self.op("save", at="08:00", sources=["woocommerce.processing"])
        self.op("run")
        handler = make_thread_chat(self.m, None, owner_access=lambda device: device["id"]=="owner")
        for tier, identity in (("chat","owner"), ("control","other"), ("control","owner")):
            reply = handler({"tier":tier,"id":identity}, "read my business brief")
            self.assertEqual("Processing orders" in reply, tier=="control" and identity=="owner")
            self.assertNotIn("#17", reply)
        self.assertFalse(self.m.recent_turns())

    def test_recover_stale_desktop_review_without_replay(self):
        import json
        def create(title):
            return self.m.request_action("desktop_sequence",title,
                        json.dumps({"window":title, "expires":time.time()+120}))[1]
        pending, executing = create("One"), create("Two")
        self.assertEqual(create("One"), pending)
        self.assertTrue(self.m.decide(executing, True))
        self.assertTrue(self.m.claim_approval(executing))
        self.m.recover_desktop_tasks()
        self.assertEqual(self.m.get_approval(executing)["status"], "executing")
        with patch("zeno.memory.time.time", return_value=time.time()+300):
            self.m.recover_desktop_tasks()
        self.assertEqual(self.m.approval_result(pending)["status"], "failed")
        self.assertEqual(self.m.approval_result(executing)["status"], "partial")
        self.assertFalse(self.m.decide(pending, True))
        self.assertFalse(self.m.claim_approval(executing))

    def test_recover_interrupted_and_backoff(self):
        from zeno import business_brief, app_roundup
        self.op("save", at="00:00", sources=["woocommerce.processing","mail.priority"])
        rev, state = self.m.business_brief()
        state.update(status="running", lease=time.time()+15)
        self.m.save_business_brief(rev, state)
        self.assertIsNone(business_brief.run(self.m))
        stamp = time.time()
        original = app_roundup._run
        def read(key):
            if key=="mail.priority":
                raise TimeoutError
            return original(key)
        with patch("zeno.business_brief.time.time", return_value=stamp+20), patch.object(app_roundup, "_run", read):
            self.assertEqual(business_brief.run(self.m), "partial")
            self.assertIsNone(business_brief.run(self.m))
        with patch("zeno.business_brief.time.time", return_value=stamp+340), patch.object(app_roundup, "_run", wraps=original) as retry:
            self.assertEqual(business_brief.run(self.m), "done")
            retry.assert_called_once_with("mail.priority")
            self.assertIsNone(business_brief.run(self.m))
