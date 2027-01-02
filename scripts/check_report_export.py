"""Rehearse a fresh goal and a replacement with a real disposable Windows exporter."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch
import uuid

from scripts.check_procedure import _FORM
from zeno import config
from zeno.brain import Brain
from zeno.conversation import run_turn
from zeno.memory import Memory


def trial(root, channel, version, wrong=False):
    events = root / (version + channel + ".events")
    report = root / "reports" / "report.md"
    before = report.read_bytes() if report.exists() else None
    job = "Batch " + uuid.uuid4().hex[:8]
    ps = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    proc = subprocess.Popen([str(ps), "-STA", "-WindowStyle", "Hidden", "-NoProfile",
                             "-NonInteractive", "-Command", _FORM],
        env=dict(os.environ, PSModulePath=str(ps.parent/"Modules"), ZENO_TITLE="Local Exporter",
                 ZENO_REPORT=str(report), ZENO_EVENTS=str(events), ZENO_JOB=job,
                 ZENO_BUILD=version, ZENO_WRONG_JOB=str(int(wrong)), ZENO_DESCRIPTOR=str(root/(channel+".target"))),
        **config.hidden_subprocess_kwargs())
    try:
        for _ in range(150):
            if events.exists() or proc.poll() is not None:
                break
            time.sleep(.1)
        assert events.exists(), "Disposable window did not start"
        active = Path(str(events)+".active")
        print("Select the Local Exporter title bar and leave it in front.", flush=True)
        for _ in range(450):
            if active.exists() or proc.poll() is not None:
                break
            time.sleep(.1)
        assert active.exists(), "Waiting for tester focus timed out. No approval requested."
        mem = Memory(root/"test.db")
        brain = Brain(mem)
        brain.voice_on = False
        try:
            prompt = ("Export the current report and tell me where it was saved."
                      if channel == "text" else "Hey Zeno, export my report")
            turn = run_turn(brain, prompt, channel)
            assert turn["status"] == "waiting_approval", turn["reply"]
            assert str(report) in turn["reply"] and job in turn["reply"]
            assert not events.read_text()
            assert (report.read_bytes() if report.exists() else None) == before
            aid = turn["approval_id"]
            answer = brain._decide_action(aid, True)
            expected = "PFRS" if version == "Exporter-1" else "X"
            assert answer.status == ("partial" if wrong else "done"), (answer, events.read_text())
            assert job in answer and str(report) in answer
            assert report.read_text(encoding="utf8") == "# Local report\n"+("Wrong batch" if wrong else job)
            assert brain._decide_action(aid, True).status == "failed"
            assert events.read_text() == expected
            print(channel, version, "approval", aid, expected, "once", job, answer.status, flush=True)
        finally:
            brain.second_brain.close()
            mem.close()
    finally:
        if proc.poll() is None:
            proc.terminate()
        proc.wait(timeout=6)


def main():
    if sys.platform != "win32":
        raise SystemExit("Windows required")
    with tempfile.TemporaryDirectory(prefix="zeno-report-") as temp:
        root = Path(temp).resolve()
        (root/"reports").mkdir()
        with patch.object(config, "CONFIG_DIR", root/"config"), \
                patch("socket.socket.connect", side_effect=AssertionError("Network")) as network, \
                patch("zeno.brain.call_brain", side_effect=AssertionError("Model")) as model:
            for channel in ("text", "voice"):
                trial(root, channel, "Exporter-1")
            trial(root, "text", "Exporter-2")
            trial(root, "voice", "Exporter-2", wrong=True)
            model.assert_not_called()
            network.assert_not_called()


if __name__ == "__main__":
    main()
