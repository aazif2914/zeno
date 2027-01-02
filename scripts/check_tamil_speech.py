"""Run installed Tamil recognition and synthesis with temporary accounts and offline fixtures."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import time

os.environ["HF_HUB_OFFLINE"]="1"

from tests.test_app_conversation import AppTests
from zeno import ears, voice, tamil


def main():
    folder=tamil.folder()
    if not tamil.ready():
        raise SystemExit("Install Tamil from Extensions first.")
    case=AppTests("test_catalog_dashboard_and_voice")
    case.setUp()
    phrases=[
        ("வணக்கம்","tamil.hello"),("என் மின்னஞ்சல்களைக் காட்டு","mail.list"),
        ("என் நினைவூட்டல்களைக் காட்டு","personal.reminders"),("இன்று என்ன வேலை","personal.day"),
        ("கடிகாரத்தில் இப்போது மணி என்ன","tamil.clock"),("என் பட்டியலைக் காட்டு","personal.shopping"),
        ("பகிர்ந்த குறிப்புகளைக் காட்டு","memory.shared")]
    try:
        from zeno import extensions,shared_notes
        sync=case.fixture.path.parent/"shared"
        sync.mkdir()
        extensions.toggle(case.brain.memory,"sync",True)
        shared_notes.connect(case.brain.memory,str(sync),"speech test fixture")
        failures=[]
        with (TemporaryDirectory() as d,patch.object(voice,"DATA_DIR",Path(d)),
              patch.object(tamil,"folder",return_value=folder),
              patch.object(case.brain,"handle",side_effect=AssertionError("No fallback in rehearsal"))):
            tamil.select(True)
            for phrase,op in phrases:
                audio=voice.synthesize(phrase,out_wav=Path(d)/"sample.wav")
                assert audio["ok"] and audio["engine"]=="piper",audio
                start=time.monotonic()
                heard=ears.transcribe_file(audio["wav"],allow_online=False)
                assert heard["ok"],heard
                elapsed=round(time.monotonic()-start,1)
                try:
                    turn=case.ask(heard["text"],channel="voice")
                    ok=turn["trace"]["operation"]==op and turn["status"]=="done"
                except AssertionError:
                    ok=False
                if not ok:
                    failures.append(op)
                print("PASS" if ok else "FAIL",op,heard["text"],elapsed,flush=True)
            case.fixture.model.assert_not_called()
            print(len(phrases)-len(failures),"/",len(phrases),"Tamil command routes")
            if failures:
                raise SystemExit("Unmatched prompts.")
    finally:
        case.doCleanups()


if __name__=="__main__":
    main()
