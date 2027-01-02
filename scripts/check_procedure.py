"""Offline Windows rehearsal. Starts a new Brain and disposable WPF exporter per trial."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch
import uuid

from zeno import config
from zeno.brain import Brain
from zeno.conversation import run_turn
from zeno.memory import Memory


_FORM = r"""
$ErrorActionPreference='Stop'
Add-Type -AssemblyName PresentationFramework
$f=New-Object System.Windows.Window
$f.Title=$env:ZENO_TITLE
$f.Width=280
$f.Height=255
$f.Left=10
$f.Top=10
$f.ShowActivated=$true
$f.ShowInTaskbar=($env:ZENO_TITLE -eq 'Local Exporter')
$panel=New-Object System.Windows.Controls.StackPanel
$f.Content=$panel
$marker=New-Object System.Windows.Controls.TextBlock
$marker.Text='App version: '+$env:ZENO_BUILD
$null=$panel.Children.Add($marker)
if ($env:ZENO_TITLE -eq 'Local Exporter') {
    $f.Width=740
    $f.Height=310
    foreach ($text in @(('Job: '+$env:ZENO_JOB),('Destination: '+$env:ZENO_REPORT))) {
        $field=New-Object System.Windows.Controls.TextBlock
        $field.Text=$text
        $null=$panel.Children.Add($field)
    }
}
$label=New-Object System.Windows.Controls.TextBlock
$label.Text='Idle'
$null=$panel.Children.Add($label)
function New-FixtureButton($text,$handler){
    $button=New-Object System.Windows.Controls.Button
    $button.Content=$text
    $button.add_Click($handler)
    $null=$panel.Children.Add($button)
    return $button
}
function Write-FixtureEvent($name){
    [IO.File]::AppendAllText($env:ZENO_EVENTS,$name)
}
$probe=New-FixtureButton 'Check service' {
    Write-FixtureEvent 'P'
    $label.Text='Exporter stopped'
    $refresh.IsEnabled=$true
}
$export=New-FixtureButton 'Export report' {
    Write-FixtureEvent 'X'
    if ($env:ZENO_TITLE -eq 'Local Exporter' -and $env:ZENO_BUILD -eq 'Exporter-2') {
        $job=$env:ZENO_JOB
        if ($env:ZENO_WRONG_JOB -eq '1') { $job='Wrong batch' }
        [IO.File]::WriteAllText($env:ZENO_REPORT,("# Local report"+[Environment]::NewLine+$job))
        $label.Text='Report ready'
    }
}
$refresh=New-FixtureButton 'Refresh descriptor' {
    Write-FixtureEvent 'F'
    [IO.File]::WriteAllText($env:ZENO_DESCRIPTOR,$env:ZENO_REPORT)
    $label.Text='Refreshed'
    $resume.IsEnabled=$true
}
$resume=New-FixtureButton 'Resume' {
    Write-FixtureEvent 'R'
    $destination=[IO.File]::ReadAllText($env:ZENO_DESCRIPTOR)
    if ($destination -eq $env:ZENO_REPORT) {
        [IO.File]::WriteAllText($destination,("# Local report"+[Environment]::NewLine+$env:ZENO_JOB))
        $label.Text='Serving'
        $status.IsEnabled=$true
    }
}
$status=New-FixtureButton 'Check status' {
    Write-FixtureEvent 'S'
    if ([IO.File]::ReadAllText($env:ZENO_REPORT).EndsWith($env:ZENO_JOB)) {
        $label.Text='Report ready'
    }
}
foreach($control in @($export,$refresh,$resume,$status)){$control.IsEnabled=$false}
if ($env:ZENO_TITLE -eq 'Local Exporter' -and $env:ZENO_BUILD -eq 'Exporter-2') {
    $export.IsEnabled=$true
    $probe.Visibility='Collapsed'
}
$f.add_ContentRendered({
    # Give the tester time to select the disposable window before requesting
    # approval. Never activate it on their behalf or reset the action log.
    [IO.File]::WriteAllText($env:ZENO_EVENTS,'')
    if ($env:ZENO_TITLE -eq 'Local Exporter') {
        $f.add_Activated({[IO.File]::WriteAllText($env:ZENO_EVENTS+'.active','')})
        if ($f.IsActive) { [IO.File]::WriteAllText($env:ZENO_EVENTS+'.active','') }
    }
})
$timer=New-Object System.Windows.Threading.DispatcherTimer
$timer.Interval=[TimeSpan]::FromSeconds(130)
$timer.add_Tick({$f.Close()})
$timer.Start()
$f.ShowDialog()|Out-Null
"""


def trial(root, title, number):
    events = root / f"events{number}"
    report = root / "reports" / "report.md"
    descriptor = root / f"target{number}"
    job = f"Disposable job {number}"
    ps = Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"
    proc = subprocess.Popen([str(ps),"-STA","-WindowStyle","Hidden","-NoProfile",
                             "-NonInteractive","-Command",_FORM],
        env=dict(os.environ, PSModulePath=str(ps.parent/"Modules"), ZENO_TITLE=title,
                 ZENO_REPORT=str(report), ZENO_EVENTS=str(events), ZENO_JOB=job,
                 ZENO_BUILD="Exporter-2" if number==3 else "Exporter-1",
                 ZENO_DESCRIPTOR=str(descriptor)), **config.hidden_subprocess_kwargs())
    try:
        for _ in range(150):
            if events.exists() or proc.poll() is not None:
                break
            time.sleep(.1)
        assert events.exists(), "Disposable window did not start"
        mem = Memory(root/"test.db")
        brain = Brain(mem)
        brain.voice_on = False
        try:
            command = f"In {title}, press Check service and verify Exporter stopped, then press Export report and verify Report ready"
            turn = run_turn(brain,command,"text" if number==1 else "voice")
            assert turn["status"] == "waiting_approval",turn
            aid = turn["approval_id"]
            assert events.read_text() == ""
            failed = 0
            if number == 3:
                assert "Learned fix" not in turn["reply"] and "Refresh descriptor" not in turn["reply"]
                assert brain._decide_action(aid,False).status=="denied"
                assert events.read_text()==""
                print("Trial 3 incompatible version blocked, no clicks.")
                return
            if number == 1:
                answer = brain._decide_action(aid,True)
                assert answer.status == "partial" and events.read_text()=="P",answer
                failed += 1
                assert not report.exists()
                turn = run_turn(brain, f"Resume desktop task {aid} with steps press Refresh descriptor and verify Refreshed, "
                                "then press Resume and verify Serving, then press Check status and verify Report ready, "
                                "check report file report.md", "voice")
                assert turn["status"]=="waiting_approval" and events.read_text()=="P",turn
                aid = turn["approval_id"]
            else:
                assert "Learned fix" in turn["reply"] and "Refresh descriptor" in turn["reply"],turn
                assert aid != mem.conn.execute("SELECT last_approval FROM desktop_procedures").fetchone()[0]
            assert not descriptor.exists()
            finished = brain._decide_action(aid,True)
            assert finished.status=="done",finished
            assert brain._decide_action(aid,True).status=="failed"
            assert events.read_text()=="PFRS"
            assert report.read_text().splitlines()==["# Local report", job]
            assert descriptor.read_text()==str(report)
            assert [row[0] for row in mem.conn.execute("SELECT successes FROM desktop_procedures")]==[number]
            assert f"{number} verified" in run_turn(brain,"Show learned fixes","text")["reply"]
            print(f"Trial {number} PID {os.getpid()} approval {aid} failed steps {failed}, "
                  f"verified report {number}, one lesson, duplicate ignored.")
        finally:
            brain.suite.close()
            brain.second_brain.close()
            mem.close()
    finally:
        if proc.poll() is None:
            proc.terminate()
        proc.wait(timeout=6)


def main():
    if sys.platform!="win32":
        raise SystemExit("This rehearsal needs Windows.")
    if len(sys.argv)==1:
        with tempfile.TemporaryDirectory(prefix="zeno-fix-") as temp:
            root=Path(temp)
            (root/"reports").mkdir()
            title="Zeno disposable "+uuid.uuid4().hex[:10]
            for number in ("1","2","3"):
                child = subprocess.run([sys.executable,"-B","-m","scripts.check_procedure",temp,title,number],
                                       capture_output=True, timeout=150, **config.hidden_subprocess_kwargs())
                if child.returncode:
                    raise RuntimeError(child.stderr.decode(errors="replace")[-1200:])
                message = child.stdout.decode(errors="replace").strip()
                assert ("incompatible version blocked" if number=="3" else f"verified report {number}") in message
                assert (root/"reports"/"report.md").read_text().endswith("Disposable job "+min(number,"2"))
                print(message,flush=True)
        return
    root=Path(sys.argv[1]).resolve()
    assert root.parent==Path(tempfile.gettempdir()).resolve() and root.name.startswith("zeno-fix-")
    with patch.object(config,"CONFIG_DIR",root/"config"), \
            patch("socket.socket.connect",side_effect=AssertionError("Unexpected network")), \
            patch("zeno.brain.call_brain",side_effect=AssertionError("Unexpected model")):
        trial(root,sys.argv[2],int(sys.argv[3]))


if __name__=="__main__":
    main()
