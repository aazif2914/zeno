"""Windows UI Automation for exact named buttons. Never infer screen coordinates."""
import os
from pathlib import Path
import re
import subprocess
import sys
import time

from . import config
from .actions import ActionResult
from .mail_conversation import result

# Window names and button captions are data. Never use them as PowerShell code.
_SCRIPT = r"""
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$root=[System.Windows.Automation.AutomationElement]::RootElement
$children=[System.Windows.Automation.TreeScope]::Children
$all=[System.Windows.Automation.Condition]::TrueCondition
$windows=@($root.FindAll($children,$all) | Where-Object {
  $_.Current.Name -eq $env:ZENO_WINDOW -and -not $_.Current.IsOffscreen
})
if ($windows.Count -ne 1) {exit 10}
$w=$windows[0]
$cond=[System.Windows.Automation.PropertyCondition]::new(
 [System.Windows.Automation.AutomationElement]::ControlTypeProperty,
 [System.Windows.Automation.ControlType]::Button)
$found=@($w.FindAll([System.Windows.Automation.TreeScope]::Descendants,$cond) |
 Where-Object {$_.Current.IsEnabled -and -not $_.Current.IsOffscreen -and
 $_.Current.Name -eq $env:ZENO_BUTTON})
if ($found.Count -ne 1) {exit 11}
$b=$found[0]
$invoke=$b.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern)
$identity=($w.Current.NativeWindowHandle,$w.Current.ProcessId,
 (Get-Process -Id $w.Current.ProcessId).StartTime.Ticks,($b.GetRuntimeId() -join '.'),$b.Current.AutomationId) -join '/'
if ($env:ZENO_EXPECT) {
 if ($identity -cne $env:ZENO_EXPECT) {exit 12}
 $invoke.Invoke()
}
[Console]::WriteLine($identity)
"""


def lookup(window, button, expected=""):
    if sys.platform != "win32":
        raise ValueError("This command requires Windows.")
    ps = Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"
    env = dict(os.environ, ZENO_WINDOW=window, ZENO_BUTTON=button, ZENO_EXPECT=expected,
               PSModulePath=str(ps.parent/"Modules"))
    p = subprocess.run([str(ps),"-NoProfile","-NonInteractive","-Command",_SCRIPT],
                       env=env,capture_output=True,timeout=12,encoding="utf8",
                       errors="replace",**config.hidden_subprocess_kwargs())
    if p.returncode == 10:
        raise ValueError("Use the exact title of one visible window.")
    if p.returncode == 11:
        raise ValueError("I need one visible, enabled button with that exact label.")
    if p.returncode == 12:
        raise ValueError("That window or button changed. Request it again.")
    if p.returncode or not p.stdout.strip():
        raise RuntimeError("Windows could not verify the button.")
    return p.stdout.strip()


def request(brain, line):
    match = re.fullmatch(r"(?:click|press) (?:the )?(.{1,80}?) button (?:in|on) (.{1,120})",line,re.I)
    if not match:
        return None
    button,window = (part.strip(' "“”') for part in match.groups())
    try:
        target = lookup(window,button)
    except ValueError as exc:
        return result(str(exc),"clarify",operation="screen.button")
    except Exception:
        return result("I couldn't inspect that Windows button.","failed",operation="screen.button")
    return brain._request_approval("window_button",f'Press “{button}” in “{window}”',
                                   dict(window=window,button=button,target=target,expires=time.time()+90))


def execute(payload):
    if not time.time() < payload.get("expires",0) <= time.time()+91 or not payload.get("target"):
        return ActionResult("Button request expired. Ask again.","failed")
    try:
        lookup(payload["window"],payload["button"],payload["target"])
    except ValueError as exc:
        return ActionResult(str(exc),"failed")
    except Exception:
        return ActionResult("Windows didn't confirm the press. Check the app before retrying.","partial")
    return ActionResult("Windows accepted the button press. Check the app for the result.","done")
