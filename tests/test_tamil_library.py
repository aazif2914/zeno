import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tests import test_app_conversation as fixtures
from zeno import config, ears, extensions, shared_notes, tamil
from zeno.connect.away import AwayChat


class Features(unittest.TestCase):
    def setUp(self):
        self.case=fixtures.AppTests("test_catalog_dashboard_and_voice")
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.brain=self.case.brain
        self.m=self.brain.memory

    def op(self,action,**kw):
        return extensions.operate(self.brain,dict(action=action,**kw))

    def test_tamil_commands(self):
        for text,op in [
            ("வணக்கம்","tamil.hello"),("என் மின்னஞ்சல்களைக் காட்டு","mail.list"),
            ("இன்று என்ன வேலை","personal.day"),("என் பட்டியலைக் காட்டு","personal.shopping"),
            ("மணி என்ன","tamil.clock"),("என் நினைவூட்டல்களைக் காட்டு","personal.reminders"),
            ("இன்று என்ன தேதி","tamil.date"),("இன்ஸ்டாகிராம் செய்திகளைக் காட்டு","instagram.threads")]:
            answer=self.case.ask(text,channel="dashboard")
            self.assertEqual(answer["trace"]["operation"],op)
            self.assertEqual(answer["status"],"done")
            self.assertRegex(answer["spoken_reply"],r"[\u0b80-\u0bff]")
        self.case.fixture.workspace.return_value="fixture"
        self.assertEqual(self.case.ask("கூகுள் பணிகளைக் காட்டு")["status"],"done")
        self.case.fixture.model.assert_not_called()

    def test_recognition_keeps_tamil(self):
        line="என்னினைவூட்டல்களைக் காட்டு."
        self.assertEqual(ears._clean_asr(line),line)
        self.assertEqual(ears._clean_asr("?!"),"")
        self.assertEqual(self.case.ask(line,channel="voice")["trace"]["operation"],"personal.reminders")
        self.assertEqual(extensions.read_alias(line),line)
        self.assertEqual(ears.strip_leading_wake_word("ஹே ஜீனோ, மணி என்ன"),(True,"மணி என்ன"))
        self.assertFalse(ears.contains_wake_word("வணக்கம் நண்பா"))
        for phrase in ("இன்று என்ன விலை","என் மின்னஞ்சல்களை அனுப்பு","என் பட்டியலை நீக்கு"):
            self.assertEqual(extensions.read_alias(extensions.speech_alias(phrase)),phrase)
        self.assertEqual(extensions.read_alias(extensions.speech_alias("என் மின்னஞ்சல்களை காட்டு.")),"check my inbox")

    def test_settings_restoration(self):
        config.set_companion(asr_model="base.en",mic_enabled=False)
        with patch.object(tamil,"ready",return_value=False),self.assertRaises(ValueError):
            self.op("tamil-select",enabled=True)
        with patch.object(tamil,"ready",return_value=True),patch.object(ears,"_whisper_model") as model:
            self.op("tamil-select",enabled=True)
            model.return_value.transcribe.return_value=([SimpleNamespace(text="வணக்கம்")],SimpleNamespace(language="ta"))
            self.assertEqual(ears._faster_whisper_transcribe("local.wav",local_only=True)["text"],"வணக்கம்")
            self.assertEqual(model.return_value.transcribe.call_args.kwargs["language"],"ta")
            self.op("tamil-select",enabled=False)
        settings=config.companion_settings()
        self.assertFalse(settings["tamil_speech"])
        self.assertFalse(settings["mic_enabled"])
        self.assertEqual(settings["asr_model"],"base.en")

    def test_library(self):
        for item in self.op("routine-list")["items"]:
            name=item["name"]
            self.op("routine-install",name=name)
            with self.assertRaises(ValueError):
                self.op("routine-install",name=name)
            self.assertTrue(any(i["name"]==name and i["installed"] for i in self.op("routine-list")["items"]))
            if name in ("shop pulse","personal checklist","paper portfolio","home check"):
                turn=self.case.ask(name,channel="voice")
                self.assertEqual(turn["trace"]["operation"],"personal.routine")
                self.assertEqual(turn["status"],"done",turn)
            self.op("routine-remove",name=name)
        self.case.fixture.model.assert_not_called()

    def test_manifests(self):
        for data in [dict(name="trusted demo",reads=["shell"]),dict(name="trusted demo",reads=["local.today"],code="print(1)"),
                     dict(name="delete files",reads=["local.today"]),dict(name="test demo",reads=[1])]:
            with self.assertRaises(ValueError):
                self.op("routine-import",manifest=json.dumps(data))
        m=json.dumps(dict(name="sample morning",reads=["local.reminders"]))
        self.assertEqual(self.op("routine-preview",manifest=m)["name"],"sample morning")
        self.assertFalse(self.m.workspace_items("personal_routine"))
        self.op("routine-import",manifest=m)
        self.assertEqual(self.case.ask("sample morning")["trace"]["operation"],"personal.routine")

    @unittest.skipUnless(sys.platform=="win32","Windows DPAPI")
    def test_away_shared_folder(self):
        root=self.m.db_path.parent
        (root/"sync").mkdir()
        (root/"away").mkdir()
        profile=SimpleNamespace(db_path=root/"away"/"notes.db")
        for p in (self.m,profile):
            shared_notes.connect(p,str(root/"sync"),"test-only sample")
        chat=AwayChat(profile.db_path,notes_owner="owner",notes_profile=profile)
        shared_notes.handle(self.m,"share note Project Atlas")
        with patch("zeno.connect.away.call_ollama",side_effect=AssertionError):
            self.assertNotIn("Atlas",chat({"id":"other"},"show shared notes"))
            self.assertIn("Atlas",chat({"id":"owner"},"find shared notes for Atlas"))
            self.assertIn("Atlas",chat({"id":"owner"},"பகிர்ந்த குறிப்புகளைக் காட்டு"))
            self.assertNotIn("Atlas",chat({"id":"other"},"பகிர்ந்த குறிப்புகளைக் காட்டு"))
            chat({"id":"owner"},"share note Project Luna")
            self.assertIn("Luna",shared_notes.handle(self.m,"show shared notes"))
            self.assertNotIn("Atlas",chat({"id":"owner"},"find shared notes for Luna"))
            self.assertNotIn(b"Atlas",profile.db_path.read_bytes())
