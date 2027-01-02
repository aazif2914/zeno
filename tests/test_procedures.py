"""B: learn only verified and approved recovery, with an independent artifact check."""
import json
import subprocess
import sys
from unittest.mock import patch
from tests import test_desktop_learning as base
from zeno import desktop_tasks as tasks
from zeno.memory import Memory

TASK = "In Local Exporter, press Check service and verify Exporter stopped, then press Export report and verify Report ready"
FIX = ("press Refresh descriptor and verify Refreshed, then press Resume and verify Serving, "
       "then press Check status and verify Report ready, check report file report.md")


class Procedures(base.LocalCase):
    def setUp(self):
        super().setUp()
        self.output = self.fx.path.parent / "reports" / "report.md"
        self.output.parent.mkdir(exist_ok=True)
        self.identity = "123/345/678/" + "B"*64 + "/" + "A"*64
        self.calls = []
        self.export = True
        self.step = self.enterContext(patch.object(tasks, "_step", side_effect=self.press))

    def press(self, window, button, expected, identity="", rid="", previous="", **options):
        if not identity:
            return self.identity, "control"
        self.calls.append(button)
        if button == "Export report":
            raise tasks.UnavailableButton("Exporter stopped")
        if button == "Check status" and self.export:
            self.output.write_text(f"# Export\n\nReport {len(self.calls)}\n",encoding="utf8")
        return True

    def proposal(self, text):
        turn = self.ask(text,channel="voice")
        self.assertEqual(turn["status"],"waiting_approval",turn)
        return turn["approval_id"]

    def broken(self):
        aid = self.proposal(TASK)
        self.assertEqual(self.approve(aid,True).status,"partial")
        return aid

    def test_forgotten_fix_cannot_be_recreated_by_pending_teaching(self):
        first, second = self.teach(), self.teach()
        self.assertEqual(self.approve(first,True).status, "done")
        self.ask("Forget learned fix 1")
        before = list(self.calls)
        self.assertEqual(self.approve(second,True).status,"failed")
        self.assertEqual(self.calls,before)
        self.assertFalse(self.saved())

    def test_exported_still_requires_file_and_host_needs_version(self):
        self.identity = self.identity.replace("B"*64,"0"*64)
        parent=self.broken()
        self.assertEqual(self.ask(f"Resume desktop task {parent} with steps {FIX}")["status"],"clarify")
        self.identity = self.identity.replace("0"*64,"B"*64)
        parent=self.broken()
        from zeno import procedures
        prior=json.loads(self.m.get_approval(parent)["payload"])
        prior["steps"]=prior["originals"]=[["Check","Stopped"],["Generate","Exported"]]
        with self.assertRaisesRegex(ValueError,"report file"):
            procedures.teach(self.m, prior, 1, FIX.split(", check")[0].replace("Report ready","Exported"))

    def test_learn_and_reuse(self):
        parent = self.broken()
        aid = self.proposal(f"Resume desktop task {parent} with steps {FIX}")
        self.assertEqual(self.approve(aid,True).status,"done")
        self.assertTrue(self.output.is_file())
        self.assertIn("Refresh descriptor",self.ask("Show learned fixes")["reply"])
        again = self.proposal(TASK)
        self.assertIn("Learned fix",self.m.get_approval(again)["detail"])
        self.assertEqual(self.calls.count("Check status"),1)
        self.assertEqual(self.approve(again,True).status,"done")
        self.assertEqual(self.calls.count("Export report"),1)
        self.assertEqual(self.calls.count("Check status"),2)
        self.fx.model.assert_not_called()

    def teach(self):
        parent=self.broken()
        return self.proposal(f"Resume desktop task {parent} with steps {FIX}")

    def learn(self):
        aid=self.teach()
        self.assertEqual(self.approve(aid,True).status,"done")
        return aid

    def saved(self):
        return [dict(row) for row in self.m.conn.execute("SELECT * FROM desktop_procedures")]

    def from_new_process(self):
        code = ("import json,sys;from pathlib import Path;from zeno.memory import Memory;"
                "from zeno.procedures import manage;m=Memory(Path(sys.argv[1]));"
                "print(json.dumps(str(manage(m,'Show learned fixes'))));m.close()")
        return json.loads(subprocess.check_output([sys.executable,"-B","-c",code,str(self.fx.path)],timeout=35))

    def test_deny_duplicate_and_revoke(self):
        aid=self.teach()
        self.assertEqual(self.approve(aid,False).status,"denied")
        self.assertFalse(self.saved())
        aid=self.learn()
        self.assertEqual(self.approve(aid,True).status,"failed")
        self.assertEqual(self.saved()[0]["successes"],1)
        self.assertIn("disabled",self.ask("Disable learned fix 1")["reply"])
        self.assertIn("disabled",self.from_new_process())
        self.assertNotIn("Learned fix",self.m.get_approval(self.proposal(TASK))["detail"])
        self.ask("Enable learned fix 1")
        reused=self.proposal(TASK)
        self.ask("Disable learned fix 1")
        self.ask("Enable learned fix 1")
        before=len(self.calls)
        self.assertEqual(self.approve(reused,True).status,"failed")
        self.assertEqual(len(self.calls),before)

    def test_replace_and_forget_survive_restart(self):
        self.learn()
        self.ask("Disable learned fix 1")
        parent=self.broken()
        updated=FIX.replace("Refresh descriptor","Reload source")
        aid=self.proposal(f"Resume desktop task {parent} with steps {updated}")
        self.assertEqual(self.approve(aid,True).status,"done")
        self.assertEqual(len(self.saved()),1)
        shown=self.from_new_process()
        self.assertIn("Reload source",shown)
        self.assertNotIn("Refresh descriptor",shown)
        waiting=self.proposal(TASK)
        self.assertIn("forgotten",self.ask("Forget learned fix 1")["reply"])
        self.assertEqual(self.approve(waiting,True).status,"failed")
        self.assertIn("No verified fixes",self.from_new_process())
        self.assertNotIn("Learned fix",self.m.get_approval(self.proposal(TASK))["detail"])

    def test_version_workspace_and_account(self):
        self.learn()
        prior=self.identity
        self.identity=prior.replace("B"*64,"C"*64)
        self.assertNotIn("Learned fix",self.m.get_approval(self.proposal(TASK))["detail"])
        self.identity=prior
        for different in (TASK.replace("Local Exporter","Other"),
                          TASK.replace("press Check service","verify account Factory, then press Check service"),
                          TASK.replace("Exporter stopped","Needs service"),
                          TASK.replace("Export report","Export orders")):
            self.assertNotIn("Learned fix",self.m.get_approval(self.proposal(different))["detail"])
        other=Memory(self.fx.path,workspace_slug="another")
        self.addCleanup(other.close)
        with patch.object(self.fx.brain,"memory",other):
            self.assertIn("No verified fixes",self.ask("Show learned fixes")["reply"])
            self.assertNotIn("Learned fix",other.get_approval(self.proposal(TASK))["detail"])

    def test_missing_report_or_stale_bytes(self):
        self.export=False
        for data in (None,b"# Last report\n\nOld result"):
            if data:
                self.output.write_bytes(data)
            aid=self.teach()
            self.assertEqual(self.approve(aid,True).status,"partial")
            self.assertIsNone(self.m.desktop_resume(aid))
            self.assertFalse(self.saved())

    def test_blocked_or_uncertain_and_changed_window(self):
        aid=self.teach()
        self.step.side_effect=[True,RuntimeError("unknown result")]
        self.assertEqual(self.approve(aid,True).status,"partial")
        self.assertIsNone(self.m.desktop_resume(aid))
        self.assertFalse(self.saved())
        self.step.side_effect=self.press
        aid=self.teach()
        self.step.side_effect=ValueError("Precondition changed")
        self.assertEqual(self.approve(aid,True).status,"failed")
        self.assertFalse(self.saved())
        self.assertEqual(self.ask(f"Resume desktop task {aid}")["status"],"clarify")

    def test_reject_mismatched_unsafe_or_unapproved(self):
        parent=self.broken()
        for invalid in (FIX.replace("Report ready","Different"),FIX.split(", check report file")[0],
                        FIX.replace("report.md","../report.md"),FIX.replace("Resume","Token 123456"),
                        FIX.replace("Refresh descriptor","person@example.com")):
            self.assertEqual(self.ask(f"Resume desktop task {parent} with steps {invalid}")["status"],"clarify")
        self.assertFalse(self.saved())
        aid=self.proposal(f"Resume desktop task {parent} with steps {FIX}")
        self.assertFalse(self.m.update_approval_payload(aid,"{}"))
        self.assertEqual(self.approve(aid,True).status,"done")
        row=str(self.saved())
        for private in ("Local Exporter","Disposable job","Report 4","123/345","@"):
            self.assertNotIn(private,row)

    def test_partial_receipt_without_block_cannot_teach(self):
        aid=self.proposal(TASK)
        self.step.side_effect=[True,RuntimeError()]
        self.assertEqual(self.approve(aid,True).status,"partial")
        self.assertEqual(self.ask(f"Resume desktop task {aid} with steps {FIX}")["status"],"clarify")
        self.assertFalse(self.saved())

    def test_only_the_invoked_task_is_learned(self):
        self.learn()
        aid=self.proposal(TASK)
        self.assertEqual(self.approve(aid,False).status,"denied")
        self.assertEqual(self.saved()[0]["successes"],1)
        self.assertFalse(self.m.conn.execute("SELECT 1 FROM conversation WHERE text LIKE '%Refresh descriptor%'").fetchone())
        self.assertIn("Learned fix",self.m.get_approval(self.proposal(TASK))["detail"])
        self.assertIn("Resume desktop task",self.ask("Help with learned fixes")["reply"])

    def test_forget_corrections_preserves_other_workspace(self):
        self.learn()
        other=Memory(self.fx.path,workspace_slug="another")
        self.addCleanup(other.close)
        with patch.object(self.fx.brain,"memory",other):
            # Teach a separate procedure inside "another"
            p_other=self.broken()
            t_other=self.proposal(f"Resume desktop task {p_other} with steps {FIX}")
            self.assertEqual(self.approve(t_other,True).status,"done")
            self.assertEqual(len(self.saved()),2)
            self.assertEqual(self.ask("Disable learned fix 1")["status"],"clarify")
            self.assertEqual(self.ask("Enable learned fix 1")["status"],"clarify")
            self.assertEqual(self.ask("Forget learned fix 1")["status"],"clarify")
            self.ask("Forget desktop corrections")
            self.assertIn("No verified fixes",self.ask("Show learned fixes")["reply"])
        self.assertEqual(len(self.saved()),1)
        self.assertEqual(self.saved()[0]["enabled"],1)
        from zeno import procedures
        fix=dict(scope=self.saved()[0]["scope"],workspace=procedures.workspace(self.m),
                 revision=self.saved()[0]["revision"],teaching=False)
        self.assertFalse(procedures.current(other,fix))

    def test_phone_approval_blocks_desktop_sequence(self):
        from zeno import phone_approval
        from zeno.connect.live import LiveConnect
        aid=self.teach()
        req=self.m.get_approval(aid)
        call_id=self.m.record_phone_approval_call(aid,9999999999.0)
        self.assertFalse(self.m.decide(aid,True,expected=req,phone_call_id=call_id))
        self.assertEqual(self.m.get_approval(aid)["status"],"pending")
        self.assertFalse(self.saved())
        pa=phone_approval.PhoneApprovals(self.fx.brain)
        with patch.object(phone_approval,"callback_url",return_value="https://example.test/twilio/approval-digit"), \
                patch.object(phone_approval.call_draft,"twilio_configured",return_value=True), \
                patch.object(phone_approval.phone_pa,"get_settings",return_value={"owner_phone":"+14155550100"}), \
                patch.object(phone_approval.call_draft,"execute_twilio_call") as dial:
            out=pa.start(aid)
        self.assertFalse(out["ok"])
        dial.assert_not_called()
        # LiveConnect must also withhold details and ticket for desktop_sequence.
        class DummyGW:
            conns={}
            registry=None
        live=LiveConnect(self.fx.brain,DummyGW())
        box=live._inbox()
        entry=next(item for item in box["requests"] if item["id"]==str(aid))
        self.assertEqual(entry["text"],"Private request. Review on the PC.")
        self.assertEqual(entry["ticket"],"")

    def test_connect_chat_blocks_desktop_commands_and_forget(self):
        from zeno.connect import chat as phone_chat
        class Reg:
            def set_thread_id(self,*_): pass
        handler=phone_chat.make_thread_chat(self.m,Reg())
        dev={"id":1,"tier":"control","thread_id":0}
        verb_first="Press Check service in Local Exporter and verify Exporter stopped, then press Export report and verify Report ready"
        with patch("zeno.providers.router.call_brain",side_effect=AssertionError("model leak")):
            for msg in ("Forget desktop corrections",TASK,verb_first,"Click Start on Demo and verify Ready",
                        "In Sales, Q4,press Start and verify Ready",
                        "Show buttons in Local Exporter","Disable learned fix 1",
                        f"Resume desktop task 1 with steps {FIX}"):
                reply=handler(dev,msg)
                self.assertIn("PC",reply)
        with patch("zeno.providers.router.call_brain",return_value={"content":"normal reply"}) as chat_model:
            for normal in ("In my opinion, the press coverage was fair","In the gym I bench press 80kg"):
                self.assertEqual(handler(dev,normal),"normal reply")
            self.assertEqual(chat_model.call_count,2)

    def test_metadata_and_recall_citation(self):
        aid=self.learn()
        row=self.saved()[0]
        self.assertEqual(row["task_type"],"windows.buttons")
        shown=self.ask("Show learned fixes")["reply"]
        self.assertIn("windows.buttons",shown)
        self.assertIn(row["app_version"][:8],shown)
        self.assertIn(f"approval #{aid}",shown)
        again=self.proposal(TASK)
        detail=self.m.get_approval(again)["detail"]
        self.assertIn(f"approval #{aid}",detail)

    def test_reuse_report_error_marks_checkpoint_blocked(self):
        first=self.learn()
        again=self.proposal(TASK)
        self.output.write_text("no heading here",encoding="utf8")
        res=self.approve(again,True)
        self.assertEqual(res.status,"partial")
        prog=self.m.conn.execute("SELECT step,state FROM desktop_progress WHERE approval_id=?",(again,)).fetchone()
        self.assertEqual(tuple(prog),(1,"blocked"))
        self.assertEqual(self.saved()[0]["successes"],1)
        self.assertEqual(self.saved()[0]["last_approval"],first)
        # Final post-step report failure must also overwrite verified checkpoint with blocked.
        self.output.write_text("# Valid\n\nInitial\n",encoding="utf8")
        self.export=False
        final_fail=self.proposal(TASK)
        res2=self.approve(final_fail,True)
        self.assertEqual(res2.status,"partial")
        total=len(json.loads(self.m.get_approval(final_fail)["payload"])["steps"])
        prog2=self.m.conn.execute("SELECT step,state FROM desktop_progress WHERE approval_id=?",(final_fail,)).fetchone()
        self.assertEqual(tuple(prog2),(total,"unverified"))
        self.assertIsNone(self.m.desktop_resume(final_fail))
        self.assertEqual(self.saved()[0]["successes"],1)
        self.assertEqual(self.saved()[0]["last_approval"],first)

    def test_report_validation_rejects_reserved_oversized_bad_md_and_hardlink(self):
        import os
        from zeno import procedures
        for bad in ("CON.md","NUL.md","prn.md","COM1.md","LPT9.md","../escape.md"):
            with self.assertRaisesRegex(ValueError,"saved workspace"):
                procedures.report_state(self.m,bad)
        parent=self.broken()
        for bad in ("CON.md","NUL.md","prn.md"):
            self.assertEqual(self.ask(f"Resume desktop task {parent} with steps {FIX.replace('report.md',bad)}")["status"],"clarify")
        self.output.write_text("missing heading\nbody\n",encoding="utf8")
        with self.assertRaises(ValueError):
            procedures.report_state(self.m,"report.md")
        self.output.write_text("# Heading only\n\n",encoding="utf8")
        with self.assertRaises(ValueError):
            procedures.report_state(self.m,"report.md")
        self.output.write_bytes(b"# H\n" + b"x"*(1_048_576))
        with self.assertRaises(ValueError):
            procedures.report_state(self.m,"report.md")
        self.output.write_text("# Valid\n\nBody\n",encoding="utf8")
        hl=self.output.parent/"hardlink.md"
        try:
            os.link(self.output,hl)
        except OSError:
            pass
        else:
            self.addCleanup(hl.unlink,missing_ok=True)
            with self.assertRaises(ValueError):
                procedures.report_state(self.m,"report.md")

    def test_paused_expired_competing_and_account_path_boundaries(self):
        # Capture an unavailable parent before learning so we test replacing an enabled fix.
        enabled_parent=self.broken()
        self.learn()
        self.assertEqual(self.ask(f"Resume desktop task {enabled_parent} with steps {FIX}")["status"],"clarify")
        # Account change & path-hash change prevent recall
        prior=self.identity
        self.identity=prior.replace("A"*64,"D"*64)
        self.assertNotIn("Learned fix",self.m.get_approval(self.proposal(TASK))["detail"])
        self.identity=prior
        acct_task=TASK.replace("press Check service","verify account Northwind, then press Check service")
        self.assertNotIn("Learned fix",self.m.get_approval(self.proposal(acct_task))["detail"])
        # Disable then race two competing teach approvals
        self.ask("Disable learned fix 1")
        p1=self.broken()
        t1=self.proposal(f"Resume desktop task {p1} with steps {FIX}")
        p2=self.broken()
        t2=self.proposal(f"Resume desktop task {p2} with steps {FIX.replace('Refresh descriptor','Reload source')}")
        self.assertEqual(self.approve(t1,True).status,"done")
        self.assertEqual(self.approve(t2,True).status,"failed")
        self.assertEqual(self.saved()[0]["successes"],1)
        # True mid-flight pause after step 0 stops reuse without incrementing successes
        reused=self.proposal(TASK)
        before=len(self.calls)
        def pause_after_first(window,button,expected,identity="",rid="",previous="",**options):
            if not identity:
                return self.identity,"control"
            self.calls.append(button)
            if button=="Check service":
                self.m.pause_automation(True)
            return True
        self.step.side_effect=pause_after_first
        self.assertEqual(self.approve(reused,True).status,"partial")
        self.assertEqual(len(self.calls),before+1)
        self.assertEqual(self.saved()[0]["successes"],1)
        self.m.pause_automation(False)
        self.step.side_effect=self.press
        before=len(self.calls)
        # Expired approval fails with zero presses
        exp=self.proposal(TASK)
        payload=json.loads(self.m.get_approval(exp)["payload"])
        payload["expires"]=0
        self.m.conn.execute("UPDATE approvals SET payload=? WHERE id=?",(json.dumps(payload),exp))
        self.m.conn.commit()
        self.assertEqual(self.approve(exp,True).status,"failed")
        self.assertEqual(len(self.calls),before)
        self.assertEqual(self.saved()[0]["successes"],1)

    def test_step_cap_nonfinal_direct_execute_and_concurrent_disable(self):
        # Direct execute with procedure and aid=0 rejected
        self.assertEqual(tasks.execute(self.m,dict(window="Local Exporter",identity=self.identity,
                         rid="c",steps=[["A","B"]],procedure={"scope":"x"}),aid=0).status,"failed")
        # Non-final unavailable button cannot teach
        three=TASK.replace("then press Export report","then press Export report and verify Mid, then press Finish and verify Done")
        aid=self.proposal(three)
        self.assertEqual(self.approve(aid,True).status,"partial")
        self.assertEqual(self.ask(f"Resume desktop task {aid} with steps {FIX.replace('Report ready','Done')}")["status"],"clarify")
        # <2 steps rejected and >6 total steps rejected
        parent=self.broken()
        self.assertEqual(self.ask(f"Resume desktop task {parent} with steps press Only and verify Report ready")["status"],"clarify")
        too_long=", then ".join(f"press S{i} and verify V{i}" for i in range(1,6))+", then press End and verify Report ready, check report file report.md"
        self.assertEqual(self.ask(f"Resume desktop task {parent} with steps {too_long}")["status"],"clarify")
        # Concurrent disable before finish_approval prevents recording
        aid=self.teach()
        req=self.m.get_approval(aid)
        self.m.decide(aid,True,expected=req)
        self.m.claim_approval(aid)
        out=tasks.execute(self.m,json.loads(req["payload"]),aid)
        self.assertEqual(out.status,"done")
        # Simulate another thread creating/disabling a row before commit
        from zeno import procedures
        fix=json.loads(req["payload"])["procedure"]
        self.m.conn.execute(
            "INSERT INTO desktop_procedures(scope,workspace,app_version,revision,enabled,prior_label,"
            "failed_button,steps,report,last_approval,verified_at,successes) VALUES(?,?,?,?,0,?,?,?,?,?,?,0)",
            (fix["scope"],fix["workspace"],"B"*64,"otherrev","Exporter stopped","Export report",
             json.dumps(json.loads(req["payload"])["steps"]),"report.md",aid,0.0))
        self.m.conn.commit()
        self.m.finish_approval(aid,out.status,out)
        self.assertEqual(self.saved()[0]["enabled"],0)
        self.assertEqual(self.saved()[0]["successes"],0)

    def test_account_change_same_prefix_and_parent_with_correction(self):
        # Teach with Account: Northwind, ensure Account: Contoso does not recall
        nw_task=TASK.replace("press Check service","verify account Northwind, then press Check service")
        co_task=TASK.replace("press Check service","verify account Contoso, then press Check service")
        parent=self.proposal(nw_task)
        self.assertEqual(self.approve(parent,True).status,"partial")
        aid=self.proposal(f"Resume desktop task {parent} with steps {FIX}")
        self.assertEqual(self.approve(aid,True).status,"done")
        self.assertNotIn("Learned fix",self.m.get_approval(self.proposal(co_task))["detail"])
        # Single-button corrected parent cannot teach multi-step fix
        p=self.broken()
        corr=self.ask(f"Resume desktop task {p} with Alternate export")
        self.assertEqual(corr["status"],"waiting_approval")
        def missing_alt(window, button, expected, identity="", rid="", previous="", **options):
            if not identity:
                return self.identity, "control"
            if button in ("Export report", "Alternate export"):
                raise tasks.UnavailableButton("Exporter stopped")
            return True
        self.step.side_effect=missing_alt
        self.assertEqual(self.approve(corr["approval_id"],True).status,"failed")
        self.assertEqual(self.ask(f"Resume desktop task {corr['approval_id']} with steps {FIX}")["status"],"clarify")

    def test_legacy_table_migrates_task_type(self):
        import sqlite3
        from zeno import procedures
        legacy=self.fx.path.parent/"legacy.db"
        con=sqlite3.connect(legacy)
        con.execute("CREATE TABLE desktop_procedures (id INTEGER PRIMARY KEY AUTOINCREMENT, scope TEXT UNIQUE NOT NULL, "
                    "workspace TEXT NOT NULL, app_version TEXT NOT NULL, revision TEXT NOT NULL, enabled INTEGER NOT NULL, "
                    "prior_label TEXT NOT NULL, failed_button TEXT NOT NULL, steps TEXT NOT NULL, report TEXT NOT NULL, "
                    "last_approval INTEGER NOT NULL, verified_at REAL NOT NULL, successes INTEGER NOT NULL)")
        con.execute("INSERT INTO desktop_procedures VALUES(1,'s1','w1',?,'r1',1,'Ready','Export','[[\"A\",\"B\"]]',"
                    "'',7,1700000000.0,2)",("B"*64,))
        con.commit()
        con.close()
        upgraded=Memory(legacy)
        self.addCleanup(upgraded.close)
        row=upgraded.conn.execute("SELECT * FROM desktop_procedures WHERE id=1").fetchone()
        self.assertEqual(row["task_type"],"windows.buttons")
        ws=procedures.workspace(upgraded)
        upgraded.conn.execute("UPDATE desktop_procedures SET workspace=? WHERE id=1",(ws,))
        upgraded.conn.commit()
        self.assertIn("windows.buttons",str(procedures.manage(upgraded,"Show learned fixes")))
