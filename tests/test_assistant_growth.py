from unittest.mock import patch
from datetime import datetime
from pathlib import Path
import threading
import queue
from tests.test_desktop_learning import LocalCase
from zeno import business_brief as brief, app_roundup
from zeno.mail_conversation import result


class Projects(LocalCase):
    def test_linked_search(self):
        brief.operate(self.m, dict(action="brief-save", at="09:00", sources=["mail.priority"]))
        book = self.fx.brain.second_brain
        project = book.save("business", "Atlas", "New store")
        client = book.save("business", "Northwind", "Private customer information")
        book.link(project,client)
        self.m.remember("Northwind follow up Tuesday")
        with patch.object(app_roundup,"_run",return_value=result("Northwind invoice 99",count=1)) as check:
            reply = self.ask("Find Atlas across my apps", channel="voice")
            self.assertIn("Tuesday",reply["reply"])
            self.assertIn("invoice 99",reply["reply"])
            self.assertNotIn("invoice",reply["spoken_reply"])
            self.assertNotIn("Private customer",str(reply))
            check.assert_called_once_with("mail.priority")
            book.unlink(project,client,"related_to")
            self.assertNotIn("invoice 99",self.ask("Find Atlas across my apps",channel="dashboard")["reply"])


class Workflow(LocalCase):
    def test_competing_recovery(self):
        from zeno.memory import Memory
        other = Memory(self.fx.path)
        self.addCleanup(other.close)
        oid = self.m.create_objective("test")
        task = self.m.create_objective_task(oid,"memory","waiting")
        with self.m.conn:
            self.m.conn.execute("UPDATE objectives SET owner_pid=12345 WHERE id=?", (oid,))
        def concurrent(pid):
            with other.conn:
                other.conn.execute("UPDATE objectives SET status='running',owner_pid=6789 WHERE id=?",(oid,))
                other.conn.execute("UPDATE objective_tasks SET status='running' WHERE id=?",(task,))
            return False
        with patch("zeno.memory._process_alive",side_effect=concurrent):
            self.m.recover_workflows()
        self.assertEqual(self.m.get_objective(oid)["tasks"][0]["status"],"running")

    def test_immediate_pause(self):
        from zeno import orchestrator
        plan = [dict(agent_id="memory",title=n,command="memory about "+n,kind="auto",approval_kind="")
                for n in ("one","two")]
        with patch.object(self.fx.brain,"handle",return_value=result("ok")) as run, \
                patch.object(orchestrator,"load_settings",return_value={}), \
                patch.object(self.m,"automation_paused",side_effect=[True,False,True]):
            orchestrator._execute_plan(self.fx.brain,"demo",plan)
            run.assert_not_called()
            orchestrator._execute_plan(self.fx.brain,"demo",plan)
            run.assert_called_once_with("memory about one")

    def test_second_review(self):
        oid = self.plan()
        self.m.finish_approval(77,"done","Verified")
        from zeno.actions import ActionResult
        with patch.object(self.fx.brain,"handle",return_value=ActionResult("Review","waiting_approval",99)), \
                patch("zeno.orchestrator.load_settings",return_value={}):
            reply = self.ask(f"continue workflow {oid}",channel="dashboard")
            self.assertEqual(reply["approval_id"],99)

    def plan(self):
        oid = self.m.create_objective("demo")
        plan = [dict(agent_id="memory",title=name,command="memory about "+name,kind="auto",approval_kind="")
                for name in ("first","second")]
        self.m.save_objective_plan(oid,plan)
        first,last = self.m.list_objective_tasks(oid)
        self.m.update_objective_task(first["id"],"waiting_approval","Review",77)
        self.m.update_objective_task(last["id"],"blocked")
        self.m.refresh_objective(oid,"Review")
        return oid

    def test_continue_after_approval(self):
        oid = self.plan()
        cmd = f"Continue workflow {oid}"
        self.assertEqual(self.ask(cmd,channel="voice")["status"],"clarify")
        self.m.finish_approval(77,"done","Verified")
        with patch.object(self.fx.brain,"handle",return_value=result("Second completed")) as run, \
                patch("zeno.orchestrator.load_settings",return_value={}):
            reply = self.ask(cmd,channel="voice")
            self.assertEqual(reply["status"],"done",reply)
            run.assert_called_once_with("memory about second")
        self.assertEqual(self.m.get_objective(oid)["status"],"done")
        self.assertIsNone(self.m.claim_remaining_plan(oid))

    def test_denied_step_blocks_resume(self):
        oid = self.plan()
        self.m.finish_approval(77,"denied","No")
        self.assertIsNone(self.m.claim_remaining_plan(oid))


class Playback(LocalCase):
    @patch("zeno.ears._should_speak",return_value=True)
    def test_missing_clause(self, _):
        from zeno import ears, voice
        q = queue.Queue()
        q.put("Unavailable.")
        q.put("The next sentence matters.")
        q.put(None)
        audio = self.fx.path.parent / "next.wav"
        def generate(text,profile,emit):
            if text.startswith("Unavailable"):
                return 0
            audio.touch()
            emit(audio)
            return 1
        with patch.object(voice,"synthesize_stream",generate), patch.object(voice,"play_wav",return_value=True) as play:
            ears._speak_stream_queue(self.fx.brain,q,"natural",voice.playback_epoch())
            play.assert_called_once_with(audio)
            self.assertFalse(audio.exists())

    @patch("zeno.ears._should_speak",return_value=True)
    def test_cancel_inflight_audio(self, _):
        from zeno import ears, voice
        entered, release, finished = threading.Event(), threading.Event(), threading.Event()
        audio = self.fx.path.parent / "late.wav"
        epoch = [1]
        def generate(text, profile, emit):
            entered.set()
            release.wait(3)
            audio.touch()
            emit(audio)
            finished.set()
            return 1
        q = queue.Queue()
        q.put("Checking that now.")
        with patch.object(voice,"playback_epoch",side_effect=lambda:epoch[0]), \
                patch.object(voice,"synthesize_stream",generate), patch.object(voice,"play_wav") as play:
            task = threading.Thread(target=ears._speak_stream_queue,args=(self.fx.brain,q,"natural",1),daemon=True)
            task.start()
            self.assertTrue(entered.wait(1))
            epoch[0] = 2
            task.join(1)
            release.set()
            self.assertFalse(task.is_alive())
            self.assertTrue(finished.wait(1))
            self.assertFalse(audio.exists())
            play.assert_not_called()


class Trends(LocalCase):
    def test_repeated_rise(self):
        brief.operate(self.m, dict(action="brief-save", at="08:00", sources=["mail.priority"]))
        with patch.object(app_roundup,"_run",side_effect=[result("private",count=i) for i in (1,2,4,8,9)]):
            for day in (1,2,3):
                brief.run(self.m,now=datetime(2026,5,day,9))
            self.assertIn("1 → 2 → 4",brief.answer(self.m))
            self.assertNotIn("private",str(self.m.business_brief()))
            brief.run(self.m,now=datetime(2026,5,5,9))
            self.assertNotIn("→",brief.answer(self.m))
            with patch.object(brief,"_scope",return_value="other"):
                brief.run(self.m,now=datetime(2026,5,6,9))
            self.assertFalse(self.m.business_brief()[1].get("history"))


class Discovery(LocalCase):
    def test_catalog_only(self):
        from zeno import extensions
        with patch("zeno.service_setup.statuses",return_value={"spotify":{"state":"Connected"}}):
            reply=self.ask("What can the operator do with Spotify?",channel="voice")["reply"]
            self.assertIn("search spotify for jazz",reply.lower())
            self.assertNotIn("show spotify devices",reply.lower())
            rows=extensions.readiness(self.fx.brain)["checks"]
            self.assertEqual(rows[0]["room"],"command")
            self.assertIn("Catalog connected",str(rows))
            self.assertNotIn("Show Spotify devices",str(rows))

    def test_setup_no_credentials(self):
        from zeno import extensions
        with patch("zeno.service_setup.statuses",return_value={"gmail":dict(state="Unverified",detail="private")}), \
                patch("zeno.providers.router.route_status",return_value={"mode":"auto","configured_keys":["private"]}):
            checks=extensions.operate(self.fx.brain,{"action":"readiness"})
            self.assertNotIn("private",str(checks))
            self.assertIn("Check my inbox",str(checks))
            self.assertIn("Unverified",str(checks))
            self.fx.model.assert_not_called()

    def test_role_guide(self):
        with patch("zeno.service_setup.statuses",return_value={"gmail":{"state":"Unverified"}}):
            turn = self.ask("What can the operator do with Gmail?",channel="voice")
            self.assertIn("Ask operator to check my inbox",turn["reply"])
            self.assertIn("Unverified",turn["reply"])
            self.fx.client.uid.assert_not_called()
            blocked = self.ask("What can sales do with Gmail?",channel="dashboard")
            self.assertEqual(blocked["status"],"clarify")
            self.assertNotIn("check my inbox",blocked["reply"])
            self.fx.model.assert_not_called()


class Adaptive(LocalCase):
    def test_route_and_explicit_override(self):
        from zeno.providers import router
        import hashlib
        from collections import deque
        with patch.object(router,"_chat_samples",deque()), \
                patch.object(router,"resolve_key",side_effect=lambda k:"fake" if k in ("gemini","groq") else ""), \
                patch.object(router,"_direct_model",return_value="demo"), \
                patch.object(router,"load_settings",return_value={"mode":"auto"}), \
                patch.object(router,"interaction_settings",return_value={"prefer_ollama":False}), \
                patch.object(router,"call_direct",return_value={"content":"hello"}) as ask:
            for name,ms in [("gemini",3),("groq",.5)]:
                for i in range(2):
                    router._record_chat((name,hashlib.sha256(b"fake").digest(),"demo"),ms,True)
            router.call_brain("hello",purpose="chat")
            self.assertEqual(ask.call_args.args[0],"groq")
            router.call_brain("hello",provider="gemini")
            self.assertEqual(ask.call_args.args[0],"gemini")
            router.call_brain("hello",mode="direct")
            self.assertEqual(ask.call_args.args[0],"gemini")
            with patch.object(router,"trace_clock",return_value=router.trace_clock()+700):
                router.call_brain("hello",purpose="chat")
                self.assertEqual(ask.call_args.args[0],"gemini")
