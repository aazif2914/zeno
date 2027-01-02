"""A3 tests use a temporary workspace, real XLSX files and a local mailbox double."""
from datetime import date
from io import BytesIO
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import unittest
from unittest.mock import patch

import requests
from tests import test_supplier_comparison as support
from zeno import review_sheet as sheet
from zeno.brain import Brain
from zeno.memory import Memory

try:
    import openpyxl
except ImportError:
    openpyxl = None

ASK = "Propose recording the invoice discrepancy for INV-17 in the review sheet."
HEADER = ("Invoice", "PO", "Supplier", "SKU", "Currency", "Difference")
ROWS = (("INV-16","PO-16","Other","SKU-B","INR",99),
        ("INV-17","PO-17","Northwind","SKU-A","INR",None),
        ("INV-18","PO-18","Other","SKU-C","INR",42))


def workbook(path, rows=ROWS):
    book = openpyxl.Workbook()
    book.active.title = "Review"
    book.active.append(HEADER)
    for row in rows:
        book.active.append(row)
    book.save(path)
    book.close()


def values(path):
    book = openpyxl.load_workbook(BytesIO(path.read_bytes()))
    try:
        return list(book.active.values)
    finally:
        book.close()


@unittest.skipUnless(openpyxl, "Requires openpyxl")
class SheetTests(unittest.TestCase):
    def setUp(self):
        self.case = support.SupplierComparison("test_chat_voice_and_retry")
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.fx = self.case.fx
        self.memory = self.fx.memory
        # Match the actual move destination even when TEMP uses a Windows 8.3 alias.
        self.path = self.fx.path.parent.resolve() / "Invoice review.xlsx"
        workbook(self.path)
        self.before = self.path.read_bytes()
        self.ask = self.case.ask
        self.decide = self.fx.brain._decide_action
        clock = self.enterContext(patch("zeno.review_sheet.date", wraps=date))
        clock.today.return_value = date(2026,5,4)

    def test_proposal(self):
        turn = self.ask(ASK)
        self.assertEqual(turn.get("status"), "waiting_approval", turn)
        self.assertTrue(turn["private_result"])
        detail = self.memory.get_approval(turn["approval_id"])["detail"]
        for phrase in ("Invoice review.xlsx","Review!F3","INV-17","PO-17","blank","INR 200.00"):
            self.assertIn(phrase, detail)
        self.assertEqual(self.path.read_bytes(), self.before)
        self.fx.model.assert_not_called()
        outcome = self.decide(turn["approval_id"],True)
        self.assertEqual(outcome.status,"done",outcome)
        self.assertEqual(values(self.path),[HEADER,ROWS[0],(*ROWS[1][:5],200),ROWS[2]])

    def propose(self, **options):
        turn=self.ask(ASK,**options)
        self.assertEqual(turn["status"],"waiting_approval",turn)
        return turn["approval_id"]

    def reopen(self):
        memory=Memory(self.fx.path)
        self.addCleanup(memory.close)
        brain=Brain(memory)
        self.addCleanup(brain.second_brain.close)
        return brain

    def test_voice_denial_and_pause(self):
        aid=self.propose(channel="voice")
        self.assertEqual(self.propose(),aid)
        self.assertFalse(self.memory.update_approval_payload(aid,"{}"))
        self.memory.pause_automation(True)
        self.assertEqual(self.decide(aid,True).status,"failed")
        self.assertEqual(self.decide(aid,False).status,"denied")
        self.assertEqual(self.decide(aid,True).status,"failed")
        self.assertEqual(self.path.read_bytes(),self.before)

    def test_missing_and_unsupported_workbooks(self):
        self.path.unlink()
        self.assertIn("Invoice review.xlsx",self.ask("Help with review sheet")["reply"])
        self.assertIn("Invoice review.xlsx",self.ask(ASK)["reply"])
        self.assertFalse(self.path.exists())
        self.path.write_bytes(b"invalid workbook")
        self.assertEqual(self.ask(ASK)["status"],"failed")
        self.assertEqual(self.path.read_bytes(),b"invalid workbook")
        self.fx.client.uid.assert_not_called()

    def test_changed_permissions_and_duplicate_reference(self):
        self.case.rows[b"12"]=self.case.message()
        self.assertEqual(self.ask(ASK)["status"],"failed")
        del self.case.rows[b"12"]
        aid=self.propose()
        self.fx.cfg.return_value["password"]=""
        self.assertEqual(self.decide(aid,True).status,"failed")
        self.assertEqual(self.path.read_bytes(),self.before)

    def test_hidden_details_and_private_mail(self):
        turn=self.ask(ASK,channel="voice")
        row=self.memory.get_approval(turn["approval_id"])
        for text in (row["payload"],row["detail"],str(turn["trace"]),turn["spoken_reply"]):
            self.assertNotIn("billing@supplier.example",text)
            self.assertNotIn("Northwind",text)
        self.assertNotIn("INV-17",turn["spoken_reply"])
        self.assertEqual(self.case.db.execute("SELECT count(*) FROM conversation").fetchone()[0],0)

    def test_no_duplicate_write_across_restart(self):
        aid=self.propose()
        self.assertEqual(self.propose(),aid)
        self.assertEqual(self.decide(aid,True).status,"done")
        saved=self.path.read_bytes()
        brain=self.reopen()
        self.assertEqual(brain._decide_action(aid,True).status,"failed")
        self.assertIn("already filled",self.ask(ASK)["reply"])
        self.assertEqual(self.path.read_bytes(),saved)
        self.path.write_bytes(self.before)
        self.assertIn("prior write",self.ask(ASK)["reply"])
        self.assertFalse(self.memory.pending_approvals())

    def test_race_and_recovery_while_active(self):
        aid=self.propose()
        other=self.reopen()
        arrived,release=threading.Event(),threading.Event()
        replace=sheet._move_new
        writes=[]
        def delayed(src,dst):
            if dst==self.path:
                writes.append(dst)
                arrived.set()
                if not release.wait(15):
                    raise TimeoutError()
            return replace(src,dst)
        outcomes=[]
        with patch.object(sheet,"_move_new",side_effect=delayed):
            t=threading.Thread(target=lambda:outcomes.append(self.decide(aid,True)))
            t.start()
            try:
                self.assertTrue(arrived.wait(10))
                sheet.recover(other.memory)
                self.assertEqual(other.memory.get_approval(aid)["status"],"executing")
                self.assertEqual(other._decide_action(aid,True).status,"failed")
            finally:
                release.set()
                t.join(15)
        self.assertEqual(writes,[self.path])
        self.assertEqual(outcomes[0].status,"done")

    def test_duplicate_missing_incompatible_and_formula_rows(self):
        for rows in (ROWS+(ROWS[1],),ROWS[:1],(tuple(["INV-17","PO-99",*ROWS[1][2:]]),),
                     ((*ROWS[1][:4],"USD",None),),((*ROWS[1][:5],"=1+1"),)):
            workbook(self.path,rows)
            raw=self.path.read_bytes()
            self.assertEqual(self.ask(ASK)["status"],"failed")
            self.assertEqual(self.path.read_bytes(),raw)
        self.assertFalse(self.memory.pending_approvals())

    def test_changed_account_and_evidence(self):
        for kind in ("account","uid","message","order"):
            with self.subTest(kind=kind):
                aid=self.propose()
                if kind=="account":
                    self.fx.cfg.return_value["user"]="somebody"
                elif kind=="uid":
                    self.fx.client.response.return_value=("UIDVALIDITY",[b"2"])
                elif kind=="message":
                    self.case.rows[b"10"]=self.case.message(qty="13",total="1300")
                else:
                    with self.case.db:
                        self.case.db.execute("UPDATE supplier_orders SET qty='9'")
                self.assertEqual(self.decide(aid,True).status,"failed")
                self.assertEqual(self.path.read_bytes(),self.before)
                self.fx.cfg.return_value["user"]="u"
                self.fx.client.response.return_value=("UIDVALIDITY",[b"1"])
                self.case.rows[b"10"]=self.case.message()

    def test_changed_workbook_and_expiry(self):
        aid=self.propose()
        workbook(self.path,ROWS+ (("INV-30","PO-30","Other","SKU-C","INR",42),))
        after=self.path.read_bytes()
        self.assertEqual(self.decide(aid,True).status,"failed")
        self.assertEqual(self.path.read_bytes(),after)
        aid=self.propose()
        with patch("zeno.review_sheet.time.time",return_value=9999999999):
            self.assertEqual(self.decide(aid,True).status,"failed")
        self.assertEqual(self.path.read_bytes(),after)

    def test_edit_during_staging(self):
        aid=self.propose()
        stage=sheet._stage
        def changed(*args):
            staged=stage(*args)
            self.path.write_bytes(b"unexpected edit")
            return staged
        with patch.object(sheet,"_stage",side_effect=changed):
            self.assertEqual(self.decide(aid,True).status,"failed")
        self.assertEqual(self.path.read_bytes(),b"unexpected edit")

    def test_timeout_after_replace(self):
        aid=self.propose()
        publish=sheet._publish
        def interrupted(*args):
            publish(*args)
            raise TimeoutError("fixture")
        with patch.object(sheet,"_publish",side_effect=interrupted) as write:
            self.assertEqual(self.decide(aid,True).status,"done")
            self.assertEqual(self.decide(aid,True).status,"failed")
            write.assert_called_once()
        self.assertEqual(values(self.path)[2][5],200)

    def test_save_failure(self):
        aid=self.propose()
        with patch.object(sheet,"_publish",side_effect=PermissionError("fixture")):
            self.assertEqual(self.decide(aid,True).status,"failed")
        self.assertEqual(self.before,self.path.read_bytes())
        self.assertEqual(self.decide(self.propose(),True).status,"done")

    def test_negative_difference(self):
        self.case.rows[b"10"]=self.case.message(qty="9",total="900")
        self.assertEqual(self.decide(self.propose(),True).status,"done")
        self.assertEqual(values(self.path)[2][5],-100)

    def crash(self, when):
        aid=self.propose()
        run=subprocess.run([sys.executable,"-B","-m","tests.test_review_sheet",str(self.fx.path),str(aid),when],
                           capture_output=True,timeout=45)
        self.assertEqual(run.returncode,74,run.stderr[-500:])
        self.assertEqual(self.memory.get_approval(aid)["status"],"executing")
        self.assertIsNone(self.memory.approval_result(aid))
        return aid

    def test_crash_before_replace(self):
        aid=self.crash("before")
        self.assertEqual(self.path.read_bytes(),self.before)
        brain=self.reopen()
        self.assertEqual(brain.memory.approval_result(aid)["status"],"failed")
        self.assert_no_staging_files()
        self.assertEqual(brain._decide_action(aid,True).status,"failed")
        self.assertEqual(self.path.read_bytes(),self.before)
        self.assertEqual(self.decide(self.propose(),True).status,"done")

    def test_crash_after_replace(self):
        aid=self.crash("after")
        saved=self.path.read_bytes()
        self.assertEqual(values(self.path)[2][5],200)
        with patch.object(sheet,"_publish",side_effect=AssertionError("replayed write")) as write:
            for _ in range(2):
                brain=self.reopen()
                self.assertEqual(brain.memory.approval_result(aid)["status"],"done")
                self.assertEqual(brain._decide_action(aid,True).status,"failed")
            write.assert_not_called()
        self.assertIn("Recovered",self.ask("Check review sheet")["reply"])
        self.assertEqual(self.path.read_bytes(),saved)
        self.assert_no_staging_files()

    def assert_no_staging_files(self):
        self.assertFalse(list(self.path.parent.glob(".zeno-review-*")))

    def test_crash_after_capture_restores_original(self):
        aid=self.crash("captured")
        self.assertFalse(self.path.exists())
        brain=self.reopen()
        self.assertEqual(brain.memory.approval_result(aid)["status"],"failed")
        self.assertEqual(self.path.read_bytes(),self.before)
        self.assert_no_staging_files()

    def test_crash_then_exact_restore_never_replays(self):
        aid=self.crash("after")
        self.path.write_bytes(self.before)
        brain=self.reopen()
        self.assertEqual(brain.memory.approval_result(aid)["status"],"partial")
        self.assertIn("prior write",self.ask(ASK)["reply"])
        self.assertEqual(self.path.read_bytes(),self.before)

    def test_external_save_at_commit(self):
        aid=self.propose()
        publish=sheet._publish
        changed=ROWS+(("INV-32","PO-32","Other","SKU-A","INR",31),)
        def changed_at_commit(*args):
            workbook(self.path,changed)
            publish(*args)
        with patch.object(sheet,"_publish",side_effect=changed_at_commit):
            self.assertEqual(self.decide(aid,True).status,"failed")
        self.assertEqual(values(self.path),[HEADER,*changed])
        self.assert_no_staging_files()

    def test_competing_editor_creates_destination(self):
        aid=self.propose()
        move=sheet._move_new
        def competing(src,dst):
            if dst==self.path:
                self.path.write_bytes(b"editor save")
            move(src,dst)
        with patch.object(sheet,"_move_new",side_effect=competing):
            self.assertEqual(self.decide(aid,True).status,"partial")
        self.assertEqual(self.path.read_bytes(),b"editor save")
        backups=list(self.path.parent.glob(".zeno-review-*.original"))
        self.assertEqual(len(backups),1)
        self.assertEqual(backups[0].read_bytes(),self.before)
        self.assertFalse(list(self.path.parent.glob(".zeno-review-*.tmp")))

    def test_changed_order_during_staging(self):
        aid=self.propose()
        stage=sheet._stage
        def changed(*args):
            staged=stage(*args)
            with self.case.db:
                self.case.db.execute("UPDATE supplier_orders SET unit_cost='7'")
            return staged
        with patch.object(sheet,"_stage",side_effect=changed):
            self.assertEqual(self.decide(aid,True).status,"failed")
        self.assertEqual(self.path.read_bytes(),self.before)
        self.assert_no_staging_files()

    def test_crash_and_external_change(self):
        aid=self.crash("after")
        workbook(self.path,ROWS+(("INV-25","PO-25","New","SKU-C","INR",40),))
        changed=self.path.read_bytes()
        brain=self.reopen()
        self.assertEqual(brain.memory.approval_result(aid)["status"],"partial")
        self.assertIn("prior write",self.ask(ASK)["reply"])
        self.assertEqual(self.path.read_bytes(),changed)

    def test_dashboard_and_phone(self):
        from zeno import dashboard
        from zeno.connect.chat import _private_reply
        self.assertIn("PC",_private_reply(self.memory,{},ASK.lower(),None))
        server=dashboard.serve_async(self.fx.brain,port=0)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url="http://127.0.0.1:"+str(server.server_port)
        with requests.Session() as session:
            session.trust_env=False
            token=re.search('name="zeno-token" content="([^"]+)"',session.get(url,timeout=8).text)[1]
            session.headers["X-Zeno-Token"]=token
            body={"text":ASK,"request_id":"aa173"}
            turn=session.post(url+"/api/chat",json=body,timeout=8).json()
            self.assertEqual(turn["status"],"waiting_approval")
            self.assertNotIn("INV-17",turn["spoken_reply"])
            self.assertEqual(session.post(url+"/api/chat",json=body,timeout=8).status_code,409)
            approvals=session.get(url+"/api/approvals",timeout=8).json()["approvals"]
            self.assertEqual(len(approvals),1)
            self.assertIn("F3",approvals[0]["detail"])
            self.assertEqual(self.path.read_bytes(),self.before)
            with patch.object(self.fx.brain,"handle",wraps=Brain.handle.__get__(self.fx.brain)):
                for status in ("done","failed"):
                    reply=session.post(url+"/api/approve",json={"id":turn["approval_id"]},timeout=10)
                    self.assertEqual(reply.json()["status"],status)
        self.assertEqual(values(self.path)[2][5],200)
        self.fx.model.assert_not_called()


def _crash_child():
    """Abrupt exit at the real commit boundary, never against an installed workspace."""
    import tempfile
    db,aid,when=sys.argv[1:]
    db=Path(db).resolve()
    assert db.name=="test.db" and Path(tempfile.gettempdir()).resolve() in db.parents
    tempfile.tempdir=str(db.parent)
    case=support.SupplierComparison("test_chat_voice_and_retry")
    case.setUp()
    case.fx.brain.memory=Memory(db)
    move=sheet._move_new
    def terminate(src,dst):
        if when=="before" and src==db.parent/sheet.NAME:
            os._exit(74)
        move(src,dst)
        if ((when=="after" and dst==db.parent/sheet.NAME)
                or (when=="captured" and src==db.parent/sheet.NAME)):
            os._exit(74)
    with patch.object(sheet,"_move_new",side_effect=terminate):
        case.fx.brain._decide_action(int(aid),True)


if __name__=="__main__":
    _crash_child()
