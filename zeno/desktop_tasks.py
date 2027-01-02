"""Bounded, user-authored Windows UI Automation sequences with visible postconditions."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time

from . import config, procedures
from .actions import ActionResult
from .mail_conversation import result
from .private_text import mask_secrets

# Only names from the owner's approved sequence are matched. Screen contents are
# never interpreted as instructions, recorded, or returned to a remote model.
_SCRIPT = r"""
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$q=ConvertFrom-Json $env:ZENO_STEP
if ($q.identity) {
 Add-Type -Namespace Zeno -Name Focus -MemberDefinition @'
 [System.Runtime.InteropServices.DllImport("user32.dll")]
 public static extern System.IntPtr GetForegroundWindow();
'@
}
$root=[System.Windows.Automation.AutomationElement]::RootElement
$children=[System.Windows.Automation.TreeScope]::Children
$all=[System.Windows.Automation.Condition]::TrueCondition
$desc=[System.Windows.Automation.TreeScope]::Descendants
function Get-Identity($w) {
 $proc=Get-Process -Id $w.Current.ProcessId
 if (!$proc.Path) {exit 12}
 $path=[Text.Encoding]::UTF8.GetBytes($proc.Path)
 $digest=[BitConverter]::ToString([Security.Cryptography.SHA256]::Create().ComputeHash($path)).Replace('-','')
 $exe=Get-Item -LiteralPath $proc.Path
 $stamp=($exe.VersionInfo.FileVersion,$exe.Length,$exe.LastWriteTimeUtc.Ticks) -join '/'
 if ($proc.ProcessName -match '^(powershell|pwsh|pythonw?|electron|wscript|cscript|javaw?|dotnet|node|chrome|msedge|firefox)$') {
   $filter=New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty,[System.Windows.Automation.ControlType]::Text)
   $markers=@($w.FindAll($desc,$filter) | Where-Object {
     !$_.Current.IsOffscreen -and !$_.Current.IsPassword -and $_.Current.Name -match '^App version: [\w.-]{1,64}$'
   })
   if ($markers.Count -eq 1) { $stamp += '/' + $markers[0].Current.Name } else { $stamp='' }
 }
 $build='0'*64
 if ($stamp) {
   $version=[Text.Encoding]::UTF8.GetBytes($stamp)
   $build=[BitConverter]::ToString([Security.Cryptography.SHA256]::Create().ComputeHash($version)).Replace('-','')
 }
 return ($w.Current.NativeWindowHandle,$w.Current.ProcessId,$proc.StartTime.Ticks,$build,$digest) -join '/'
}
function Get-BoundWindow {
 $a=@($root.FindAll($children,$all) | Where-Object {
   $_.Current.Name -eq $q.window -and -not $_.Current.IsOffscreen
 })
 if ($a.Count -ne 1) {exit 10}
 $w=$a[0]
 if (-not $w.Current.IsEnabled) {exit 16}
 $id=Get-Identity $w
 if ($q.identity -and $id -cne $q.identity) {exit 12}
 if ($q.button) {
    $textType=[System.Windows.Automation.ControlType]::Text
    $textCond=[System.Windows.Automation.PropertyCondition]::new(
       [System.Windows.Automation.AutomationElement]::ControlTypeProperty,$textType)
    if ($q.export) {
       $labels=@($w.FindAll($desc,$textCond) | Where-Object {
          !$_.Current.IsOffscreen -and !$_.Current.IsPassword
       } | ForEach-Object { $_.Current.Name })
       $jobs=@($labels -match '^Job:')
       $paths=@($labels -match '^Destination:')
       $versions=@($labels -match '^App version:')
       if ($jobs.Count -ne 1 -or $paths.Count -ne 1 -or $versions.Count -ne 1 -or
           $paths[0] -cne ('Destination: '+$q.export.path) -or
           $jobs[0] -cnotmatch '^Job: [A-Za-z0-9][A-Za-z0-9 _.-]{0,63}$') {exit 23}
       if ($versions[0] -cne ('App version: '+$q.export.version)) {
          if (!$q.identity -and $versions[0] -ceq 'App version: Exporter-2') {exit 24}
          exit 23
       }
       foreach ($marker in @($jobs[0],$paths[0],$versions[0])) {
          if (!(Test-Label $w $marker)) {exit 23}
       }
       $script:exportJob=$jobs[0].Substring(5)
       if ($q.export.job -and $q.export.job -cne $script:exportJob) {exit 23}
    }
    $accounts=@($w.FindAll($desc,$textCond) | Where-Object {
       !$_.Current.IsOffscreen -and !$_.Current.IsPassword -and $_.Current.Name -match '^Account:\s*'
    })
    if ($q.account -or $accounts.Count) {
       $label='Account: '+$q.account
       if (!$q.account -or $accounts.Count -ne 1 -or $accounts[0].Current.Name -cne $label) {exit 19}
       if (!(Test-Label $w $label)) {exit 19}
    }
 }
 return $w
}
function Find-VisibleControl($window,$name,$type) {
 $cond=[System.Windows.Automation.PropertyCondition]::new(
   [System.Windows.Automation.AutomationElement]::ControlTypeProperty,$type)
 $window.FindAll($desc,$cond) | Where-Object {
   -not $_.Current.IsOffscreen -and $_.Current.Name -eq $name -and -not $_.Current.IsPassword
 }
}
function Assert-Recovery($window) {
 if (!$q.unavailable) {return}
 $prior=@(Find-VisibleControl $window $q.unavailable ([System.Windows.Automation.ControlType]::Button))
 if ($prior.Count -gt 1 -or ($prior.Count -eq 1 -and $prior[0].Current.IsEnabled)) {exit 21}
 if (Test-Label $window $q.goal) {exit 21}
}
function Test-Label($window,$name) {
 $texts=@(Find-VisibleControl $window $name ([System.Windows.Automation.ControlType]::Text))
 if ($texts.Count -gt 1) {exit 17}
 if (!$texts.Count) {return $false}
 $walker=[System.Windows.Automation.TreeWalker]::ControlViewWalker
 $node=$walker.GetParent($texts[0])
 while ($node -and !$node.Equals($window)) {
    if ($node.Current.ControlType -eq [System.Windows.Automation.ControlType]::Button) {exit 17}
    $node=$walker.GetParent($node)
 }
 return ($null -ne $node)
}
$timer=[Diagnostics.Stopwatch]::StartNew()
do {
 $w=Get-BoundWindow
 if (!$q.button) {
    $names=@($w.FindAll($desc,$all) | Where-Object {
       $_.Current.ControlType -eq [System.Windows.Automation.ControlType]::Button -and
       !$_.Current.IsOffscreen -and !$_.Current.IsPassword -and $_.Current.IsEnabled
    } | Select-Object -First 24 | ForEach-Object {$_.Current.Name})
    [Console]::WriteLine((ConvertTo-Json -InputObject $names -Compress))
    exit 0
 }
 if (Test-Label $w $q.expected) {exit 13}
 if ($q.previous -and !(Test-Label $w $q.previous)) {exit 14}
 Assert-Recovery $w
 $buttons=@(Find-VisibleControl $w $q.button ([System.Windows.Automation.ControlType]::Button))
 if ($buttons.Count -eq 1 -and $buttons[0].Current.IsEnabled) {break}
 if ($buttons.Count -gt 1 -or !$q.previous -or $q.rid) {exit 11}
 if ($timer.ElapsedMilliseconds -ge 2500) {exit 20}
 Start-Sleep -Milliseconds 100
} while ($true)
$b=$buttons[0]
$rid=$b.GetRuntimeId() -join '.'
$invoke=$b.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern)
if (-not $q.identity) {
 $id=Get-Identity $w
 $binding=$id+'|'+$rid
 if ($q.export) { $binding+='|'+$script:exportJob }
 [Console]::WriteLine($binding)
 exit 0
}
if ($q.rid -and $q.rid -cne $rid) {exit 12}
function Assert-Target {
 $win=Get-BoundWindow
 Assert-Recovery $win
 if (Test-Label $win $q.expected) {exit 13}
 if ($q.previous -and !(Test-Label $win $q.previous)) {exit 14}
 $current=@(Find-VisibleControl $win $q.button ([System.Windows.Automation.ControlType]::Button))
 if ($current.Count -ne 1 -or ($current[0].GetRuntimeId() -join '.') -cne $rid) {exit 12}
 if ($b.Current.Name -ne $q.button -or -not $b.Current.IsEnabled -or $b.Current.IsOffscreen) {exit 12}
 if ([Zeno.Focus]::GetForegroundWindow().ToInt64() -ne $win.Current.NativeWindowHandle) {exit 22}
}
# A dashboard approval leaves the dashboard in front. Allow an explicit
# switch to the target on the first step only. Never steal focus.
if ($q.rid) {
 $focusTimer=[Diagnostics.Stopwatch]::StartNew()
 while ([Zeno.Focus]::GetForegroundWindow().ToInt64() -ne $w.Current.NativeWindowHandle) {
    if ($focusTimer.ElapsedMilliseconds -ge 5000) {exit 22}
    Start-Sleep -Milliseconds 100
 }
}
Assert-Target
# Ask the parent after the potentially slow accessibility checks.
[Console]::WriteLine('permission')
[Console]::Out.Flush()
if ([Console]::ReadLine() -cne 'continue') {exit 18}
Assert-Target
# The second scan can take long enough for authorization to change.
$handle=$w.Current.NativeWindowHandle
[Console]::WriteLine('permission')
[Console]::Out.Flush()
if ([Console]::ReadLine() -cne 'continue') {exit 18}
if ($w.Current.NativeWindowHandle -ne $handle -or !$w.Current.IsEnabled -or
    $w.Current.IsOffscreen -or $w.Current.Name -ne $q.window) {exit 12}
if (($b.GetRuntimeId() -join '.') -cne $rid -or $b.Current.Name -ne $q.button -or
    $b.Current.ControlType -ne [System.Windows.Automation.ControlType]::Button -or
    $b.Current.IsPassword -or !$b.Current.IsEnabled -or $b.Current.IsOffscreen) {exit 12}
$invoke=$b.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern)
if ([Zeno.Focus]::GetForegroundWindow().ToInt64() -ne $handle) {exit 22}
[Console]::WriteLine('attempt')
[Console]::Out.Flush()
$invoke.Invoke()
$timer=[Diagnostics.Stopwatch]::StartNew()
do {
 Start-Sleep -Milliseconds 125
 $w=Get-BoundWindow
 if (Test-Label $w $q.expected) {
    Start-Sleep -Milliseconds 120
    $w=Get-BoundWindow
    if (Test-Label $w $q.expected) {[Console]::WriteLine('verified');exit 0}
 }
} while ($timer.Elapsed.TotalSeconds -lt 5)
exit 15
"""
_LOCK = threading.Lock()
_PROMPT = 'Try “In Demo, press Start and verify Ready, then press Save and verify Saved”.'
_FAILURE = {10:"I need exactly one visible window with that title.",
            11:"I need exactly one visible, enabled button with that label.",
            12:"The window or control changed.",
            13:"The expected result was already visible. I skipped the press.",
            14:"The previous result is no longer visible.",
            16:"This window is blocked. Check for an open dialog.",
            17:"I need a unique status label outside a button.",
            18:"Paused or expired before the press.",
            19:"I need one matching “Account: name” label. Use “In Demo, verify account Northwind, then press Start and verify Ready”.",
            20:"The button is still unavailable.",
            21:"The original action or its result changed. Review the current window.",
            22:"Another window is in front. Check for a dialog and switch back to the approved window.",
            23:"Check the Local Exporter version, job and destination. I need one matching set of labels."}


class UnavailableButton(ValueError):
    """A named final control was missing or disabled before invocation."""


class DirectExportLayout(ValueError):
    """Only a read-only probe found the supported direct-export layout."""


def _check(value):
    if (not isinstance(value,str) or not 1<=len(value)<=120 or mask_secrets(value)!=value
            or not value.isprintable() or any(c in value for c in ";|<>")):
        raise ValueError("Use plain labels without secrets, scripts or line breaks.")
    return value


def _step(window,button,expected,identity="",rid="",previous="",*,authorized=None,account="",unavailable="",goal="",export=None):
    if sys.platform!="win32":
        raise ValueError("Verified desktop tasks require Windows.")
    ps=Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"
    request=dict(window=window,button=button,expected=expected,identity=identity,rid=rid,previous=previous,
                 account=account,unavailable=unavailable,goal=goal)
    if export is not None:
        request["export"] = export
    with subprocess.Popen([str(ps),"-NoProfile","-NonInteractive","-Command",_SCRIPT],
                        env=dict(os.environ,PSModulePath=str(ps.parent/"Modules"),ZENO_STEP=json.dumps(request)),
                        stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                        encoding="utf8",errors="replace",**config.hidden_subprocess_kwargs()) as proc:
        # Include UIA startup, foreground handoff and postcondition polling.
        timer = threading.Timer(20,proc.kill)
        timer.start()
        try:
            first = proc.stdout.readline()
            checks = 0
            while first.strip() == "permission":
                checks += 1
                permit = checks <= 2 and authorized and authorized()
                proc.stdin.write("continue\n" if permit else "stop\n")
                proc.stdin.flush()
                first = proc.stdout.readline()
            lines = (first + proc.stdout.read()).strip().splitlines()
            proc.wait()
        finally:
            timer.cancel()
            if proc.poll() is None:
                proc.kill()
    if proc.returncode == 24 and not identity and export and "attempt" not in lines:
        raise DirectExportLayout()
    if proc.returncode in _FAILURE and "attempt" not in lines:
        if proc.returncode == 20:
            raise UnavailableButton(_FAILURE[20])
        raise ValueError(_FAILURE[proc.returncode])
    if not proc.returncode:
        if not button:
            return [_check(name) for name in json.loads(lines[0]) if name]
        binding = r"-?\d+/\d+/\d+/[A-F0-9]{64}/[A-F0-9]{64}\|[-\d.]+"
        if export is not None:
            binding += r"\|[A-Za-z0-9][A-Za-z0-9 _.-]{0,63}"
        if not identity and len(lines)==1 and re.fullmatch(binding,lines[0]):
            return lines[0].split("|")
        if identity and checks == 2 and lines==["attempt","verified"]:
            return True
    raise RuntimeError("No confirmed change.")


def parse(text):
    line=text.strip(" .!?")
    if not re.search(r"\b(?:verify|wait for|confirm)\b",line,re.I):
        return None
    first=re.fullmatch(r"in (.+?)(?:,\s*| )((?:click|press) .+)",line,re.I)
    alt=re.fullmatch(r"((?:click|press) .+?) (?:in|on) (.+?) (and (?:verify|confirm|wait for) .+)",line,re.I)
    if not (first or alt):
        return None
    window,actions=first.groups() if first else (alt[2],alt[1]+" "+alt[3])
    steps=[]
    for phrase in re.split(r",?\s+(?:and )?then\s+",actions,flags=re.I):
        m=re.fullmatch(r"(?:click|press) (?:the )?(.+?)(?: button)? and (?:verify|confirm|wait for) (.+)",phrase,re.I)
        if not m or len(steps)>=6:
            raise ValueError(_PROMPT+" Use up to six steps.")
        button,label=(_check(v.strip(' "“”')) for v in m.groups())
        if re.search(r"\b(?:then|and (?:press|click|send|delete|run))\b",label,re.I):
            raise ValueError(_PROMPT)
        steps.append([button,label])
    return _check(window.strip(' "“”')),steps


def parse_target(line):
    """Share the Windows grammar between offline preview and reviewed execution."""
    account = ""
    first = re.search(r"[, ]+(verify account|click|press)\b",line,re.I)
    if line.lower().startswith("in ") and first and first[1].lower()=="verify account":
        target = re.fullmatch(
            r"in (.+?),? verify account (.+?),? (?:and )?then ((?:click|press) .+)", line, re.I)
        if not target:
            raise ValueError(_FAILURE[19])
        account = _check(target[2].strip())
        line = f"In {target[1]}, {target[3]}"
    plan = parse(line)
    if account and not plan:
        raise ValueError(_PROMPT)
    return (*plan, account) if plan else None


def _scope(identity, window, previous, step, account=""):
    key = [identity.split("/")[-1], window, previous, step]
    if account:
        key.append(account)
    return hashlib.sha256(json.dumps(key).encode()).hexdigest()


def request(brain,line):
    extra = {}
    changes = []
    try:
        line = line.strip(" .!?")
        if line.lower() == "forget desktop corrections":
            brain.memory.forget_desktop_lessons()
            return result("Cleared saved button corrections.", operation="desktop.forget")
        inspect = re.fullmatch(r"(?:list|show) (?:the )?buttons in (.+)",line.strip(" .!?"),re.I)
        if inspect:
            names = _step(_check(inspect[1]), "", "")
            return result(("Enabled buttons · " + " · ".join(names)) if names else
                          "I found no enabled buttons.", operation="desktop.inspect")
        resume = re.fullmatch(r"resume desktop task #?(\d{1,12})(?: with (.+))?",line,re.I)
        if resume:
            parent = int(resume[1])
            teaching = bool(resume[2] and resume[2].lower().startswith("steps "))
            prior = brain.memory.desktop_resume(parent, unavailable=teaching)
            if not prior:
                raise ValueError("No safe checkpoint. Check the window and request a new task.")
            index, payload = prior
            old = json.loads(payload)
            if old.get("workspace") != procedures.workspace(brain.memory):
                raise ValueError("This task belongs to a different workspace or an earlier version. Start a new review.")
            if old.get("procedure"):
                raise ValueError("Inspect the previous fix and start a fresh task. I won't replay a partial repair.")
            window = old["window"]
            account = _check(old["account"]) if "account" in old else ""
            steps = old["steps"][index:]
            previous = old["steps"][index-1][1] if index else old.get("previous","")
            extra.update(parent=parent,previous=previous,originals=old.get("originals",old["steps"])[index:])
            guard = {}
            if teaching:
                steps, fix = procedures.teach(brain.memory,old,index,resume[2][6:])
                extra["procedure"] = fix
                guard = dict(unavailable=fix["failed"],goal=steps[-1][1])
                changes.append(f"Learn only after verification · {previous} · {fix['failed']} unavailable")
            elif resume[2]:
                correction = _check(resume[2])
                extra["lesson"] = _scope(old["identity"],window,previous,extra["originals"][0],account)
                changes.append(f"Save after verification · {steps[0][0]} → {correction}")
                steps[0][0] = correction
            identity,rid=_step(window,*steps[0],previous=previous,account=account,**guard)
            if identity != old["identity"]:
                raise ValueError("The window changed. Start a new task.")
        else:
            plan=parse_target(line)
            if not plan:
                return None
            window,steps,account=plan
            identity,rid=_step(window,*steps[0],account=account)
            extra["originals"] = [pair[:] for pair in steps]
            found = procedures.recall(brain.memory,identity,window,account,steps)
            # Keep the first button as an explicit anchor for repeated tasks.
            for i in range(1,len(steps)):
                key = _scope(identity,window,steps[i-1][1],steps[i],account)
                learned = brain.memory.desktop_lesson(key)
                if learned:
                    changes.append(f"Saved correction · {steps[i][0]} → {learned}")
                    steps[i][0] = _check(learned)
            if found and steps == extra["originals"]:
                from datetime import datetime
                suffix, fix = found
                when = datetime.fromtimestamp(fix["verified_at"]).strftime("%Y-%m-%d %H:%M") if fix.get("verified_at") else "earlier"
                changes.append(f"Learned fix #{fix['id']} · {fix['successes']} verified "
                               f"(last approval #{fix['last_approval']}, {when}) · "
                               f"after {steps[-2][1]}, only if {fix['failed']} is still unavailable")
                steps = steps[:-1] + suffix
                extra["procedure"] = fix
        if extra.get("procedure",{}).get("report"):
            changes.append("Require a new or changed Markdown report · reports/" + extra["procedure"]["report"])
    except ValueError as e:
        return result(str(e),"clarify",operation="desktop.verify")
    except Exception:
        return result("I couldn't inspect this app's accessibility controls.","failed",operation="desktop.verify")
    detail=f"Windows · {window}\n"+"\n".join(
        f"{i}. Press “{button}” and verify “{label}”" for i,(button,label) in enumerate(steps,1))
    if account:
        extra["account"] = account
        detail += f"\nRequired visible account label · Account: {account}"
    if changes:
        detail += "\n" + "\n".join(changes)
    detail += ("\nAfter approval, switch to the target window within five seconds and keep it in front."
               "\nApproval expires after two minutes. Zeno stops at the first unverified step.")
    pending = brain._request_approval("desktop_sequence",detail,dict(
        window=window,steps=steps,identity=identity,rid=rid,expires=time.time()+120,
        workspace=procedures.workspace(brain.memory),**extra))
    if "procedure" not in extra:
        return pending
    answer = result(detail+"\n"+pending,pending.status,operation="desktop.fix",
                    spoken="Review the proposed fix in Inbox. I haven't pressed anything.")
    answer.approval_id = pending.approval_id
    return answer


def execute(memory,data,aid=0):
    if not _LOCK.acquire(blocking=False):
        return ActionResult("Another desktop task is running. No controls pressed.","failed")
    try:
        steps=data.get("steps",[])
        if aid and data.get("workspace") != procedures.workspace(memory):
            return ActionResult("Workspace changed. Start a new desktop review.","failed")
        if (not 1<=len(steps)<=6 or not data.get("identity") or not data.get("rid")
                or any(not isinstance(s,list) or len(s)!=2 for s in steps)):
            return ActionResult("Invalid desktop task.","failed")
        window=_check(data["window"])
        target = {"account":_check(data["account"])} if "account" in data else {}
        if "export" in data:
            from . import report_export
            if not report_export.valid(memory, data, aid):
                return ActionResult("Review the export again. The approved plan is invalid.", "failed")
            target["export"] = data["export"]
        for pair in steps:
            for field in pair:
                _check(field)
        verified=[]
        def progress():
            last = f" Last verified: “{verified[-1]}”." if verified else ""
            return f"Verified {len(verified)}/{len(steps)}." + last
        fix = data.get("procedure")
        if fix and not aid:
            return ActionResult("A fix requires a fresh approval.","failed")
        def authorized():
            now = time.time()
            return (not memory.automation_paused() and now < data.get("expires",0) <= now + 121
                    and ("export" not in target or steps[index][0] == "Check status"
                         or report_export.unchanged(memory, target["export"]))
                    and (not fix or procedures.current(memory,fix)))
        for index,(button,label) in enumerate(steps):
            if not authorized():
                if aid and index:
                    memory.desktop_checkpoint(aid,index,"blocked")
                if "export" in target:
                    from . import report_export
                    return ActionResult(
                        report_export.interruption_receipt(data, len(verified), reason="Paused, expired or changed before press."),
                        "partial" if index else "failed",
                    )
                return ActionResult(f"Paused, expired or changed. {progress()}",
                                    "partial" if index else "failed")
            guard = {}
            if fix and index == fix["start"]:
                guard = dict(unavailable=fix["failed"],goal=steps[-1][1])
                if fix["report"]:
                    try:
                        before = procedures.report_state(memory,fix["report"])
                    except (OSError,ValueError):
                        if aid and index:
                            memory.desktop_checkpoint(aid,index,"blocked")
                        return ActionResult("I couldn't verify the report destination.","partial" if index else "failed")
            if not index and data.get("parent") and not memory.desktop_resume(data["parent"],claim=True):
                return ActionResult("That checkpoint was already used.","failed")
            if aid:
                memory.desktop_checkpoint(aid,index,"uncertain")
            try:
                if not _step(window,button,label,data["identity"],data["rid"] if not index else "",
                             verified[-1] if verified else data.get("previous",""),
                             **target, **guard, **({"authorized":authorized} if aid else {})):
                    raise RuntimeError
            except ValueError as e:
                if fix and index >= fix["start"] and fix.get("teaching") is False and str(e) not in (_FAILURE[18], _FAILURE[22]):
                    procedures.record_failure(memory, fix)
                hint = ""
                if aid:
                    missing = isinstance(e,UnavailableButton) and index == len(steps)-1 and not fix and "export" not in target
                    memory.desktop_checkpoint(aid,index,"unavailable" if missing else "blocked")
                    if not fix and "export" not in target:
                        hint = f" Try “resume desktop task {aid}” or add “with <correct button>”."
                        if missing:
                            hint += " For multiple steps, ask “Help with learned fixes”."
                if "export" in target:
                    from . import report_export
                    return ActionResult(
                        report_export.interruption_receipt(data, len(verified), reason=f"Stopped before “{button}”. {e}"),
                        "partial" if index else "failed",
                    )
                return ActionResult(f"{progress()} Stopped before “{button}”. {e}"+hint,
                                    "partial" if index else "failed")
            except Exception:
                if fix and index >= fix["start"] and fix.get("teaching") is False:
                    procedures.record_failure(memory, fix)
                if "export" in target:
                    from . import report_export
                    return ActionResult(
                        report_export.interruption_receipt(
                            data, len(verified),
                            reason=f"Timed out or lost confirmation for “{label}” after requesting “{button}”.",
                        ),
                        "partial",
                    )
                return ActionResult(f"{progress()} I couldn't confirm “{label}” after "
                                    f"requesting “{button}”. Check the window before retrying.","partial")
            verified.append(label)
            if aid:
                memory.desktop_checkpoint(aid,index+1,"verified")
        if "export" in target:
            return report_export.receipt(memory, target["export"], aid)
        if data.get("lesson"):
            memory.desktop_lesson(data["lesson"],steps[0][0])
        if fix and fix["report"]:
            try:
                after = procedures.report_state(memory,fix["report"])
                if not after or before == after:
                    raise ValueError()
            except (OSError,ValueError):
                if aid:
                    memory.desktop_checkpoint(aid,len(steps),"unverified")
                if not fix["teaching"]:
                    procedures.record_failure(memory, fix)
                return ActionResult("The window changed but I couldn't verify a new report. Inspect it before retrying.","partial")
        answer = ActionResult(f"Verified {len(steps)}/{len(steps)} in {window} · "+" → ".join(verified),"done")
        if fix:
            answer.verified_fix = True
        return answer
    finally:
        _LOCK.release()
