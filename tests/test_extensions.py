import hashlib
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch, MagicMock

from tests import test_operator_foundation as fixtures
from zeno import device_plugins as devices, extensions as ext, secure_updates as updates, shared_notes, storage_map
from zeno.connect.chat import _private_reply


class Extensions(unittest.TestCase):
    def setUp(self):
        c = fixtures.Foundation("test_dashboard_real_entry")
        c.setUp()
        self.addCleanup(c.doCleanups)
        self.c, self.b, self.m = c,c.brain,c.memory
        self.root = c.memory.db_path.parent

    def run_op(self,action,**kw):
        return ext.operate(self.b,dict(action=action,**kw))

    def test_storage_and_limits(self):
        self.assertIn("Enable",self.c.ask("show disk map")["reply"])
        self.run_op("toggle",key="disk",enabled=True)
        d = self.root/"Downloads"
        (d/"folder").mkdir(parents=True)
        (d/"folder"/"sample").write_bytes(b"123")
        (d/"sample").write_bytes(b"12")
        with patch.object(Path,"home",return_value=self.root):
            scan = self.run_op("disk")
            self.assertEqual(scan["total"],5)
            self.assertEqual(scan["rows"][0],dict(name="folder",size=3))
            self.assertTrue(storage_map.scan(limit=1)["partial"])
            self.assertIn("2 files",self.c.ask("what's taking up space in Downloads",channel="voice")["reply"])
            with self.assertRaises(ValueError):
                self.run_op("disk",area="../")
        with self.assertRaises(ValueError):
            ext.toggle(self.m,"shell",True)

    @unittest.skipUnless(sys.platform=="win32","Windows protected storage")
    def test_multidevice(self):
        folder = self.root/"sync"
        other = self.root/"profile2"
        for f in (folder,other):
            f.mkdir()
        second = SimpleNamespace(db_path=other/"test.db")
        ext.toggle(self.m,"sync",True)
        phrase = "test-only-passphrase"
        self.run_op("sync-connect",folder=str(folder),secret=phrase)
        with self.assertRaises(ValueError):
            shared_notes.connect(second,str(folder),"wrong-passphrase")
        shared_notes.connect(second,str(folder),phrase)
        self.assertIn("Saved",self.c.ask("share note Birthday on Friday")["reply"])
        response = shared_notes.handle(second,"show shared notes")
        self.assertIn("Birthday on Friday",response)
        self.assertNotIn("Birthday",_private_reply(self.m,{"tier":"control"},"show shared notes",lambda d:False))
        self.assertIn("Birthday",_private_reply(self.m,{"tier":"control"},"show shared notes",lambda d:True))
        path = next(folder.glob("zeno-note-*.bin"))
        self.assertNotIn(b"Birthday",path.read_bytes())
        self.assertNotIn(b"Birthday",self.m.db_path.read_bytes())
        old = path.read_bytes()
        edit = "correct shared note " + response.splitlines()[1][:8] + " to Birthday on Saturday"
        self.assertEqual(shared_notes.handle(second, edit, phone=True).status, "failed")
        self.assertEqual(old, path.read_bytes())
        self.assertIn("Corrected", self.c.ask(edit)["reply"])
        self.assertNotEqual(old[:12], path.read_bytes()[:12])
        recalled = shared_notes.handle(second, "What do you remember about Birthday across devices?")
        self.assertIn("Saturday", recalled)
        self.assertNotIn("Friday", recalled)
        self.assertNotIn(b"Saturday", self.m.db_path.read_bytes())
        shared_notes.handle(second,"forget shared note "+response.splitlines()[1][:8])
        self.assertFalse(path.exists())
        self.assertEqual(shared_notes.handle(self.m,"show shared notes").trace["items"],0)
        path.write_bytes(b"corrupt")
        self.assertEqual(shared_notes.handle(self.m,"show shared notes").status,"partial")
        self.run_op("sync-disconnect")
        self.assertFalse(shared_notes.configured(self.m))

    @unittest.skipUnless(sys.platform=="win32","Windows protected storage")
    def test_printer_approval_once(self):
        ext.toggle(self.m,"printer",True)
        with self.assertRaises(ValueError):
            self.run_op("printer-save",url="http://example.com",secret="private-key")
        self.run_op("printer-save",url="https://example.test",secret="private-key")
        self.assertNotIn(b"private-key",devices._printer_file(self.m).read_bytes())
        calls = []
        def http(method,url,**kw):
            calls.append(method)
            self.assertFalse(kw["allow_redirects"])
            self.assertEqual(kw["headers"]["X-Api-Key"],"private-key")
            if method=="POST":
                self.assertEqual(kw["json"],dict(command="pause",action="pause"))
                return SimpleNamespace(status_code=204)
            return SimpleNamespace(status_code=200,json=lambda:dict(state="Paused" if "POST" in calls else "Printing",
                     job={"file":{"path":"cube.gcode"}},progress={"completion":45}))
        with patch("requests.Session.request",side_effect=http):
            self.assertIn("45.0%",self.c.ask("check my 3d printer")["reply"])
            turn=self.c.ask("pause my print",channel="voice")
            self.assertIn("Approval",turn["reply"])
            self.assertNotIn("POST",calls)
            n=int(turn["reply"].split("#")[1].split()[0])
            self.assertEqual(self.b._decide_action(n,True).status,"done")
            self.b._decide_action(n,True)
            self.assertEqual(calls.count("POST"),1)

    def test_game_version_binding(self):
        ext.toggle(self.m,"games",True)
        changes=[]
        current = ["1.0 2.0"]
        def winget(game,update=False):
            if update:
                changes.append(update)
                current[0] = update
            return SimpleNamespace(stdout="OpenTTD OpenTTD.OpenTTD "+current[0]+" winget",returncode=0)
        with patch.object(devices,"_winget",side_effect=winget):
            self.assertIn("2.0",self.c.ask("check for updates for OpenTTD")["reply"])
            action = self.run_op("games-request",game="OpenTTD")
            self.assertFalse(changes)
            current[0]="1.0 3.0"
            self.assertEqual(self.b._decide_action(action["approval_id"],True).status,"failed")
            self.assertFalse(changes)
            act = ext.conversation(self.b,"update game OpenTTD")
            self.assertEqual(self.b._decide_action(act.approval_id,True).status,"done")
            self.assertEqual(changes,["3.0"])

    def test_disable_blocks_pending(self):
        ext.toggle(self.m,"printer",True)
        with patch.object(devices,"_printer",return_value=("Printing",40,"id",{"path":"object"})) as printer:
            n=self.run_op("printer-request")["approval_id"]
            ext.toggle(self.m,"printer",False)
            self.assertEqual(self.b._decide_action(n,True).status,"failed")
            printer.assert_called_once()

    def test_signed_stage(self):
        with self.assertRaises(ValueError):
            ext.toggle(self.m,"updates",True)
        data=b"test bytes only"
        d=hashlib.sha256(data).hexdigest()
        asset={"browser_download_url":f"https://github.com/{updates._REPO}/releases/download/v99.0.0/{updates._NAME}",
               "size":len(data),"digest":"sha256:"+d}
        meta = MagicMock()
        meta.json.return_value={"tag_name":"v99.0.0","assets":[asset]}
        response = MagicMock()
        response.__enter__.return_value.iter_content.return_value=[data]
        with patch.object(updates,"identity",return_value="signed"),patch.object(updates,"signature",return_value=("signed","99.0.0")) as sig,patch("requests.get",side_effect=[meta,response]),patch.object(updates.subprocess,"Popen") as start:
            ext.toggle(self.m,"updates",True)
            message=updates.stage(self.b)
            start.assert_not_called()
            n=int(message.split("#")[1].split()[0])
            sig.return_value=("different","99.0.0")
            self.assertEqual(self.b._decide_action(n,True).status,"failed")
            start.assert_not_called()
            sig.return_value=("signed","99.0.0")
            updates._file(self.m,d).write_bytes(b"tampered")
            self.assertEqual(updates.launch(self.m,dict(version="99.0.0",digest=d)).status,"failed")
            start.assert_not_called()

    def test_local_refuses_bad_answer(self):
        from zeno.providers import ollama
        with patch.object(ollama,"chat_models",return_value=[ollama.selected_model()]),patch.object(ollama,"call_ollama",return_value={"content":"wrong"}),patch("zeno.config.select_zeno_mode") as mode:
            with self.assertRaises(ValueError):
                self.run_op("local-use")
            mode.assert_not_called()

    def test_custom_plugin_and_removal(self):
        path=self.root/"hello.py"
        path.write_text("print(1)")
        ref=self.run_op("plugin-register",name="Demo",path=str(path))
        action=self.run_op("plugin-request",id=ref["id"])
        self.assertIn("Demo",str(self.run_op("catalog")["plugins"]))
        self.run_op("plugin-remove",id=ref["id"])
        self.assertTrue(path.exists())
        self.assertEqual(self.b._decide_action(action["approval_id"],True).status,"failed")

    def test_language_and_button_guard(self):
        for command in ("पता", "update my email"):
            self.assertEqual(ext.read_alias(command),command)
        for command in ("mostrar mapa de disco", "डिस्क मैप दिखाओ", "ഡിസ്ക് മാപ്പ് കാണിക്കൂ"):
            self.assertEqual(self.c.ask(command)["trace"]["operation"],"extensions.disk")
        with patch("zeno.window_controls.lookup",side_effect=["identity",ValueError("Button moved")]) as op:
            r=ext.conversation(self.b,"press the Test button in Demo")
            self.assertEqual(op.call_count,1)
            self.assertEqual(self.b._decide_action(r.approval_id,True).status,"failed")
            op.assert_called_with("Demo","Test","identity")

    def test_hand_clutch(self):
        from zeno import hand_tracking as h
        landmarks = [SimpleNamespace(x=0.,y=.2) for _ in range(21)]
        landmarks[17].x=.5
        detector=MagicMock()
        detector.process.return_value.multi_hand_landmarks=[SimpleNamespace(landmark=landmarks)]
        with patch.object(h,"_runtime",return_value=(None,"solutions")),patch.object(h,"_detector_key",("solutions",)),patch.object(h,"_detector",detector):
            self.assertTrue(h.detect(None)["pinch"])
            landmarks[4].x=.4
            self.assertFalse(h.detect(None)["pinch"])

    @unittest.skipUnless(sys.platform=="win32","Windows protected storage")
    def test_face_template(self):
        import numpy as np
        ext.toggle(self.m,"face",True)
        a=np.eye(128,dtype="<f4")[0]
        with patch("zeno.face_greeting.feature",side_effect=[a,a,np.roll(a,1)]):
            self.run_op("face-enroll")
            self.assertNotIn(a.tobytes(),(self.root/"face-greeting.dat").read_bytes())
            self.assertIn("Welcome",self.run_op("face-match")["message"])
            self.assertIn("couldn't",self.run_op("face-match")["message"])
        self.run_op("face-forget")
        self.assertFalse(self.run_op("catalog")["face"])
