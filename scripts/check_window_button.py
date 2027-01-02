"""Exercise UI Automation against an isolated WPF button with no side effects."""
from pathlib import Path
import os
import subprocess
import threading
import time
import uuid
from tests.test_operator_foundation import Foundation
from zeno import config

_FORM = r"""
$ErrorActionPreference='Stop'
Add-Type -AssemblyName PresentationFramework
$f=New-Object System.Windows.Window
$f.Title=$env:ZENO_TEST_TITLE
$f.Width=225
$f.Height=265
$f.ShowInTaskbar=$false
$f.ShowActivated=$true
$f.Left=10
$f.Top=10
$b=New-Object System.Windows.Controls.Button
$b.Content='Test counter'
$b.add_Click({[IO.File]::AppendAllText($env:ZENO_COUNTER,'1')})
$panel=New-Object System.Windows.Controls.StackPanel
$first=New-Object System.Windows.Controls.Button
$first.Content='Prepare'
$second=New-Object System.Windows.Controls.Button
$second.Content='Finish'
$second.IsEnabled=$false
$status=New-Object System.Windows.Controls.TextBlock
$status.Text='Waiting'
$account=New-Object System.Windows.Controls.TextBlock
$account.Text='Local fixture'
$accountTimer=New-Object System.Windows.Threading.DispatcherTimer
$accountTimer.Interval=[TimeSpan]::FromMilliseconds(80)
$accountTimer.add_Tick({
    $path=$env:ZENO_COUNTER+'.account'
    if ([IO.File]::Exists($path)) { $account.Text=[IO.File]::ReadAllText($path) }
    $rename=$env:ZENO_COUNTER+'.rename'
    $next=if ([IO.File]::Exists($rename)) { 'Stage' } else { 'Prepare' }
    if ($first.Content -ne $next) {
        $first.Content=$next
        [System.Windows.Automation.AutomationProperties]::SetName($first,$next)
    }
})
$accountTimer.Start()
$timer=New-Object System.Windows.Threading.DispatcherTimer
$timer.Interval=[TimeSpan]::FromMilliseconds(1650)
$timer.add_Tick({$timer.Stop();$second.IsEnabled=$true})
$first.add_Click({
    [IO.File]::AppendAllText($env:ZENO_COUNTER,'A')
    $status.Text='Ready'
    $second.IsEnabled=$false
    $timer.Start()
})
$second.add_Click({
    [IO.File]::AppendAllText($env:ZENO_COUNTER,'B')
    $status.Text='Completed'
})
$duplicate=New-Object System.Windows.Controls.Button
$duplicate.Content='Duplicate'
$duplicate.add_Click({
    [IO.File]::AppendAllText($env:ZENO_COUNTER,'D')
    $status.Text='Repeated'
    $echo=New-Object System.Windows.Controls.TextBlock
    $echo.Text='Repeated'
    $null=$panel.Children.Add($echo)
})
$block=New-Object System.Windows.Controls.Button
$block.Content='Block'
$block.add_Click({$f.IsEnabled=$false})
foreach($control in @($b,$first,$second,$status,$duplicate,$block,$account)){$null=$panel.Children.Add($control)}
$f.Content=$panel
[System.Windows.Automation.AutomationProperties]::SetName($f,$env:ZENO_TEST_TITLE)
[System.Windows.Automation.AutomationProperties]::SetName($b,'Test counter')
$f.add_ContentRendered({[IO.File]::WriteAllText($env:ZENO_COUNTER,'')})
$t=New-Object System.Windows.Threading.DispatcherTimer
$t.Interval=[TimeSpan]::FromSeconds(230)
$t.add_Tick({$f.Close()})
$t.Start()
$f.ShowDialog() | Out-Null
"""


def main():
    fixture = Foundation("test_dashboard_real_entry")
    fixture.setUp()
    try:
        ps = Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"
        name = "Zeno Test "+uuid.uuid4().hex[:6]
        counter = fixture.path.parent / "presses.txt"
        proc = subprocess.Popen([str(ps),"-STA","-WindowStyle","Hidden","-NoProfile","-NonInteractive","-Command",_FORM],
              env=dict(os.environ,PSModulePath=str(ps.parent/"Modules"),ZENO_TEST_TITLE=name,ZENO_COUNTER=str(counter)),
              **config.hidden_subprocess_kwargs())
        try:
            for _ in range(100):
                if counter.exists():
                    break
                time.sleep(.1)
            assert counter.exists(), "Test window was unavailable"
            turn=fixture.ask("press the Test counter button in "+name,channel="voice")
            assert "Approval #" in turn["reply"],turn["reply"]
            assert counter.read_text()==""
            n=int(turn["reply"].split("#")[1].split()[0])
            answer=fixture.brain._decide_action(n,True)
            assert answer.status=="done",answer
            fixture.brain._decide_action(n,True)
            time.sleep(.3)
            assert counter.read_text()=="1"
            assert "Prepare" in fixture.ask(f"Show buttons in {name}",channel="dashboard")["reply"]
            command=f"In {name}, press Prepare and verify Ready, then press Finish and verify Completed"
            plan=fixture.ask("Preview: "+command,channel="voice")
            assert plan["status"]=="preview" and "Completed" in plan["reply"],plan
            assert counter.read_text()=="1"
            turn=fixture.ask(command,channel="voice")
            assert turn["status"]=="waiting_approval",turn["reply"]
            assert counter.read_text()=="1"
            rename=Path(str(counter)+".rename")
            rename.touch()
            time.sleep(.35)
            assert "Stage" in fixture.ask(f"Show buttons in {name}",channel="dashboard")["reply"]
            stale=fixture.brain._decide_action(turn["approval_id"],True)
            assert stale.status=="failed" and counter.read_text()=="1",stale
            revised=command.replace("press Prepare","press Stage")
            turn=fixture.ask(revised,channel="voice")
            assert turn["status"]=="waiting_approval" and counter.read_text()=="1",turn
            aid=turn["approval_id"]
            answer=fixture.brain._decide_action(aid,True)
            assert answer.status=="done" and "2/2" in answer,answer
            rename.unlink()
            time.sleep(.35)
            print("Renaming a live control invalidated review. The new name required a fresh approval.")
            fixture.brain._decide_action(aid,True)
            assert counter.read_text()=="1AB"
            print("Two buttons verified against changing Windows labels. Repeated approval had no effect.")
            turn=fixture.ask(f"In {name}, press Prepare and verify Missing, then press Finish and verify Completed",channel="dashboard")
            assert turn["status"]=="waiting_approval",turn["reply"]
            answer=fixture.brain._decide_action(turn["approval_id"],True)
            assert answer.status=="partial" and counter.read_text()=="1ABA",answer
            receipts=fixture.brain.memory.desktop_receipts()
            # Unverified result, approved renamed control, rejected stale control.
            assert [r["status"] for r in receipts]==["partial","done","failed"],receipts
            assert "2/2" in receipts[1]["output"]
            retry=fixture.ask(f"Resume desktop task {turn['approval_id']}",channel="voice")
            assert retry["status"]=="clarify",retry
            already=fixture.ask(f"Please in {name}, press Prepare and verify Ready",channel="dashboard")
            assert already["status"]=="clarify" and counter.read_text()=="1ABA",already["status"]
            print("Unverified label stopped the sequence before the second press.")
            # Reset the fixture to Completed before a deliberately wrong second label.
            done=fixture.ask(f"In {name}, press Finish and verify Completed",channel="dashboard")
            assert fixture.brain._decide_action(done["approval_id"],True).status=="done"
            broken=command.replace("press Finish","press Finalize")
            task=fixture.ask(broken,channel="voice")["approval_id"]
            assert fixture.brain._decide_action(task,True).status=="partial"
            assert counter.read_text()=="1ABABA"
            proposal=fixture.ask(f"Resume desktop task {task} with Finish",channel="voice")
            assert proposal["status"]=="waiting_approval",proposal
            assert fixture.brain._decide_action(proposal["approval_id"],True).status=="done"
            assert counter.read_text()=="1ABABAB"
            learned=fixture.ask(broken,channel="dashboard")
            assert "Saved correction" in fixture.memory.get_approval(learned["approval_id"])["detail"]
            assert fixture.brain._decide_action(learned["approval_id"],True).status=="done"
            assert counter.read_text()=="1ABABABAB"
            print("Blocked task resumed only its remaining press. Saved correction required fresh approval.")
            aid=fixture.ask(command,channel="dashboard")["approval_id"]
            def pause():
                for _ in range(120):
                    if counter.read_text().endswith("A"):
                        time.sleep(.65)
                        fixture.memory.pause_automation(True)
                        return
                    time.sleep(.05)
            thread=threading.Thread(target=pause)
            thread.start()
            assert fixture.brain._decide_action(aid,True).status=="partial"
            thread.join()
            assert counter.read_text().endswith("A")
            fixture.memory.pause_automation(False)
            aid=fixture.ask(f"In {name}, press Duplicate and verify Repeated",channel="dashboard")["approval_id"]
            assert fixture.brain._decide_action(aid,True).status=="partial"
            assert fixture.memory.desktop_resume(aid) is None
            assert fixture.ask(f"In {name}, press Prepare and verify Repeated",channel="voice")["status"]=="clarify"
            marker=Path(str(counter)+".account")
            marker.write_text("Account: Northwind",encoding="utf8")
            time.sleep(.4)
            guarded=f"In {name}, verify account Northwind, then press Block and verify Unavailable"
            assert fixture.ask(f"In {name}, press Block and verify Unavailable")["status"]=="clarify"
            plan=fixture.ask("Preview: "+guarded,channel="voice")
            assert plan["status"]=="preview" and "Northwind" in plan["reply"],plan
            aid=fixture.ask(guarded,channel="dashboard")["approval_id"]
            assert aid and "Account: Northwind" in fixture.memory.get_approval(aid)["detail"]
            marker.write_text("Account: Fabrikam",encoding="utf8")
            time.sleep(.4)
            denied=fixture.brain._decide_action(aid,True)
            assert denied.status=="failed" and "account" in denied.lower(),denied
            marker.write_text("Account: Northwind",encoding="utf8")
            time.sleep(.4)
            aid=fixture.ask(guarded,channel="dashboard")["approval_id"]
            assert aid
            print("Plan preview requested no click. A changed account stopped an approved press.")
            assert fixture.brain._decide_action(aid,True).status=="partial"
            assert fixture.ask(command,channel="voice")["status"]=="clarify"
            assert counter.read_text().endswith("AD")
            print("Pause, blocked window and duplicate labels stopped execution.")
            fixture.model.assert_not_called()
            print("Windows UI Automation verified, zero presses before review, one after two approvals.")
        finally:
            if proc.poll() is None:
                proc.terminate()
            proc.wait(timeout=5)
    finally:
        fixture.doCleanups()


if __name__=="__main__":
    main()
