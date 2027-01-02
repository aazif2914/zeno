"""A2 previews through the same entry points as real user requests."""
import unittest
import re
from unittest.mock import patch

import requests

from tests import test_supplier_comparison as support
from zeno import turn_lifecycle

PLAN = "Show me the plan for comparing yesterday's Northwind invoice with the purchase order."


class PreviewTests(unittest.TestCase):
    def setUp(self):
        self.case = support.SupplierComparison("test_chat_voice_and_retry")
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.fx = self.case.fx
        self.ask = self.case.ask

    def test_private_preview(self):
        with patch("zeno.mail_reader.read", side_effect=AssertionError("mail access")), \
             patch("zeno.desktop_tasks._step", side_effect=AssertionError("window access")):
            for channel in ("text", "voice"):
                turn = self.ask(PLAN, channel=channel)
                self.assertEqual(turn["status"], "preview")
                self.assertTrue(turn["private_result"])
                self.assertEqual(turn["trace"]["items"], 5)
                self.assertNotIn("Northwind", turn["spoken_reply"] + str(turn["trace"]))
                self.assertEqual(turn_lifecycle.snapshot(self.fx.brain)[0]["phase"], "preview")
                for phrase in ("Northwind", "mailbox", "SKU", "currency", "private", "unknown"):
                    self.assertIn(phrase, turn["reply"])
                self.assertIn("manual review on duplicate references",turn["reply"])
                self.assertNotIn("INV-17", turn["reply"])
        self.fx.model.assert_not_called()
        self.fx.client.uid.assert_not_called()
        self.fx.workspace.assert_not_called()
        self.fx.cfg.assert_not_called()
        for table in ("approvals", "conversation", "supplier_records"):
            self.assertEqual(self.case.db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0], 0)

    def test_alternate_phrasing_and_direct_comparison(self):
        for line in ("How would you compare yesterday’s Northwind invoice with the PO?",
                     "Could you show me the steps to compare yesterday's Northwind invoice against the purchase order, please?",
                     "Preview: " + support.ASK):
            turn = self.ask(line, channel="voice")
            self.assertEqual(turn["status"], "preview", line)
        self.fx.client.uid.assert_not_called()
        for channel in ("text","voice"):
            self.case.assert_report(self.ask(support.ASK,channel=channel))

    def test_disconnected_mail_is_not_reported_as_checked(self):
        self.fx.cfg.return_value = dict(user="",password="",host="example")
        turn = self.ask(PLAN)
        self.assertIn("unknown",turn["reply"])
        self.fx.cfg.assert_not_called()
        self.assertIn("Apps",self.ask(support.ASK)["reply"])
        self.fx.client.uid.assert_not_called()

    def test_private_phone_and_attachments(self):
        from zeno.connect.chat import _private_reply
        self.assertIn("PC",_private_reply(self.fx.memory,{},PLAN.lower(),None))
        with patch.object(self.fx.brain,"chat",side_effect=AssertionError("unexpected model")):
            turn=self.ask(PLAN,attachments=[{"name":"test.txt","text":"untrusted"}])
        self.assertTrue(turn["private_result"])
        self.assertEqual(turn["status"],"clarify")
        self.assertNotIn("untrusted",str(turn))

    def test_no_selection_leaks_through_preview(self):
        self.case.rows[b"12"]=self.case.message(ref="INV-19")
        self.assertEqual(self.ask(support.ASK)["status"],"clarify")
        self.assertEqual(self.ask(PLAN)["status"],"preview")
        reader=self.fx.brain.mail_conversation
        reader.handle("Use the second one",0,self.fx.memory)
        self.assertFalse(any("PEEK[]" in str(c) for c in self.fx.client.uid.call_args_list))

    def test_desktop_preview_and_account_binding(self):
        from zeno import desktop_tasks
        line = "In Demo, verify account Northwind, then press Prepare and verify Ready, then press Finish and verify Completed"
        with patch.object(desktop_tasks,"_step") as step:
            for channel in ("text","voice"):
                turn=self.ask("Preview: "+line,channel=channel)
                self.assertEqual(turn["status"],"preview")
                for field in ("Demo","Northwind","Prepare","Ready","Finish","Completed"):
                    self.assertIn(field,turn["reply"])
                self.assertNotIn("Northwind",turn["spoken_reply"])
                self.assertFalse(turn["approval_id"])
            step.assert_not_called()
            step.side_effect=[("window","button"),True,ValueError("Account changed")]
            aid=self.ask(line)["approval_id"]
            self.assertIn("Account: Northwind",self.fx.memory.get_approval(aid)["detail"])
            answer=self.fx.brain._decide_action(aid,True)
            self.assertEqual(answer.status,"partial")
            self.assertIn("1/2",answer)
            self.assertEqual([c.kwargs["account"] for c in step.call_args_list],["Northwind"]*3)
            step.side_effect=[("window","button"),True]
            second=self.ask(f"Resume desktop task {aid} with Save")["approval_id"]
            self.assertIn("Account: Northwind",self.fx.memory.get_approval(second)["detail"])
            self.assertEqual(self.fx.brain._decide_action(second,True).status,"done")
            self.assertEqual(step.call_args.kwargs["account"],"Northwind")
            key=("window","Demo","Ready",["Finish","Completed"])
            self.assertEqual(self.fx.memory.desktop_lesson(desktop_tasks._scope(*key,"Northwind")),"Save")
            self.assertFalse(self.fx.memory.desktop_lesson(desktop_tasks._scope(*key,"Fabrikam")))
            self.assertFalse(self.fx.memory.desktop_lesson(desktop_tasks._scope(*key)))

    def test_invalid_preview_never_runs(self):
        with patch("zeno.desktop_tasks._step",side_effect=AssertionError("unexpected control access")):
            for request in ("Preview: In Demo, press Save",
                            "Preview: In Demo, press A and verify B" + ", then press A and verify B"*6,
                            PLAN[:-1] + " then send my mail"):
                turn=self.ask(request)
                self.assertEqual(turn["status"],"clarify",request)
                self.assertTrue(turn["private_result"])
                self.assertFalse(turn["approval_id"])
        self.fx.client.uid.assert_not_called()

    def test_desktop_legacy_and_preview_help(self):
        from zeno.desktop_tasks import parse_target
        self.assertIn("verify account Northwind", self.ask("Help with task previews")["reply"])
        plan=parse_target("In Demo, press Next and verify Account ready")
        self.assertEqual(plan, ("Demo", [["Next","Account ready"]], ""))
        with self.assertRaises(ValueError):
            parse_target("In Demo, verify account Northwind, press Next and verify Ready")

    def test_dashboard_preview_then_explicit_run(self):
        from zeno import dashboard
        server=dashboard.serve_async(self.fx.brain,port=0)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url="http://127.0.0.1:"+str(server.server_port)
        with requests.Session() as session:
            session.trust_env=False
            token=re.search('name="zeno-token" content="([^"]+)"',session.get(url,timeout=8).text)[1]
            session.headers["X-Zeno-Token"]=token
            body={"text":PLAN,"request_id":"abcd101"}
            preview=session.post(url+"/api/chat",json=body,timeout=8).json()
            self.assertEqual(preview["status"],"preview")
            self.assertEqual(session.post(url+"/api/chat",json=body,timeout=8).status_code,409)
            self.fx.client.uid.assert_not_called()
            self.assertNotIn("Northwind invoice","\n".join(self.case.db.iterdump()))
            self.assertEqual(self.case.db.execute("SELECT count(*) FROM operation_checks").fetchone()[0],0)
            direct={"text":support.ASK,"request_id":"abcd102"}
            self.case.assert_report(session.post(url+"/api/chat",json=direct,timeout=8).json())
            self.assertEqual(self.case.db.execute(
                "SELECT count(*) FROM operation_checks WHERE operation='supplier.compare'").fetchone()[0],1)
