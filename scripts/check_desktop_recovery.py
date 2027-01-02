"""Exercise real UI Automation only in a disposable Sample window and its owned dialog."""

import os
from pathlib import Path
import subprocess
import time
from unittest.mock import patch
import uuid

from scripts.check_window_button import _FORM
from tests.test_operator_foundation import Foundation
from zeno import config, desktop_tasks as tasks
from zeno.brain import Brain
from zeno.conversation import run_turn
from zeno.memory import Memory

_EXTRA = r"""
$script:dialog = New-Object System.Windows.Window
$dialog.Title='Zeno test blocker'
$dialog.Width=220
$dialog.Height=90
$dialog.Content='Approval interruption fixture'
$dialog.Owner=$f
$second.Content='Finalize'
$script:gate = New-Object System.Windows.Threading.DispatcherTimer
$gate.Interval=[TimeSpan]::FromMilliseconds(50)
$gate.add_Tick({
    $signal=$env:ZENO_COUNTER+'.signal'
    if (![IO.File]::Exists($signal)) {return}
    $value=[IO.File]::ReadAllText($signal)
    if ($value -eq 'block') {
        $dialog.Show()
        $null=$dialog.Activate()
    } elseif ($value -eq 'rename') {
        $second.Content='Complete'
        [System.Windows.Automation.AutomationProperties]::SetName($second,'Complete')
    } elseif ($value -eq 'return') {
        $dialog.Hide()
        $null=$f.Activate()
    }
    [IO.File]::Delete($signal)
})
$gate.Start()
"""


def main():
    case = Foundation("test_dashboard_real_entry")
    case.setUp()
    try:
        name = "Zeno Sample " + uuid.uuid4().hex[:8]
        counter = case.path.parent / "sample"
        signal = Path(str(counter) + ".signal")
        form = _FORM.replace(
            "$f.add_ContentRendered({", "$f.add_ContentRendered({" + _EXTRA
        )
        ps = (
            Path(os.environ["SystemRoot"])
            / "System32/WindowsPowerShell/v1.0/powershell.exe"
        )
        proc = subprocess.Popen(
            [
                str(ps),
                "-STA",
                "-WindowStyle",
                "Hidden",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                form,
            ],
            env=dict(
                os.environ,
                PSModulePath=str(ps.parent / "Modules"),
                ZENO_TEST_TITLE=name,
                ZENO_COUNTER=str(counter),
            ),
            **config.hidden_subprocess_kwargs(),
        )

        def change(mode):
            signal.write_text(mode, encoding="ascii")
            for _ in range(50):
                time.sleep(0.05)
                if not signal.exists():
                    time.sleep(0.2)
                    return
            raise AssertionError("Fixture did not respond")

        try:
            for _ in range(120):
                if counter.exists() or proc.poll() is not None:
                    break
                time.sleep(0.1)
            assert counter.exists(), "Fixture did not start"
            command = f"In {name}, press Prepare and verify Ready, then press Finalize and verify Completed"
            initial = case.ask(command, channel="voice")
            assert initial["status"] == "waiting_approval", initial
            aid = initial["approval_id"]
            real = tasks._step

            checks = []

            def pause_during_scan(window, button, *args, **kwargs):
                allow = kwargs["authorized"]

                def pause():
                    decision = allow()
                    checks.append(decision)
                    if len(checks) == 1:
                        case.memory.pause_automation(True)
                    return decision

                return real(window, button, *args, **dict(kwargs, authorized=pause))

            with patch.object(tasks, "_step", side_effect=pause_during_scan):
                paused = case.brain._decide_action(aid, True)
            assert checks == [True, False] and paused.status == "failed", (checks, paused)
            assert counter.read_text() == ""
            print("Paused after initial authorization. Zero presses.")
            case.memory.pause_automation(False)
            aid = case.ask(command, channel="voice")["approval_id"]
            rename = Path(str(counter) + ".rename")
            checks.clear()

            def rename_during_permission(window, button, *args, **kwargs):
                allow = kwargs["authorized"]

                def rename_button():
                    decision = allow()
                    checks.append(decision)
                    if len(checks) == 2:
                        rename.touch()
                        time.sleep(0.4)
                    return decision

                return real(window, button, *args, **dict(kwargs, authorized=rename_button))

            with patch.object(tasks, "_step", side_effect=rename_during_permission):
                stale = case.brain._decide_action(aid, True)
            assert checks == [True, True] and stale.status == "failed", (checks, stale)
            assert counter.read_text() == ""
            print("Renamed at final authorization. Zero presses.")
            rename.unlink()
            time.sleep(0.4)
            aid = case.ask(command, channel="voice")["approval_id"]

            def interrupt(window, button, *args, **kwargs):
                if button == "Finalize" and "authorized" in kwargs:
                    allow = kwargs["authorized"]

                    def switch():
                        # Change focus after the control was found, before the press.
                        change("block")
                        return allow()

                    kwargs["authorized"] = switch
                return real(window, button, *args, **kwargs)

            with patch.object(tasks, "_step", side_effect=interrupt):
                reply = case.brain._decide_action(aid, True)
            print("Interruption:", reply.status, counter.read_text(), reply)
            assert reply.status == "partial" and counter.read_text() == "A"
            change("return")
            change("rename")
            case.memory.close()
            memory = Memory(case.path)
            try:
                brain = Brain(memory)
                brain.voice_on = False
                turn = run_turn(
                    brain, f"Resume desktop task {aid} with Complete", "text"
                )
                assert (
                    turn["status"] == "waiting_approval" and counter.read_text() == "A"
                ), turn
                review = turn["approval_id"]
                done = brain._decide_action(review, True)
                assert done.status == "done", done
                assert brain._decide_action(review, True).status == "failed"
                assert counter.read_text() == "AB"
                print("Restarted, reapproved, counters AB, duplicate denied.")
            finally:
                memory.close()
        finally:
            if proc.poll() is None:
                proc.terminate()
            proc.wait(timeout=10)
    finally:
        case.doCleanups()


if __name__ == "__main__":
    main()
