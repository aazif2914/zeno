"""Phase C — hands: desktop control (click/type/key/scroll), macros, workspaces.

Execution is ALWAYS via the approvals queue (kind=desktop_control /
macro_run): the command creates a pending approval describing exactly
what will happen; `approve <id>` executes it. pyautogui is optional —
without it, actions report honestly instead of pretending.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from .config import hidden_subprocess_kwargs, DATA_DIR

MACROS_FILE = DATA_DIR / "macros.json"


def _pyautogui():
    try:
        import pyautogui  # type: ignore
        return pyautogui
    except Exception:
        return None


def perform(action: dict) -> dict:
    """Execute one approved desktop action dict {do, x, y, text, key, seconds}."""
    pag = _pyautogui()
    if pag is None:
        return {"ok": False, "detail": "pyautogui not installed "
                                       "(pip install pyautogui) — action not performed"}
    do = str(action.get("do") or "").lower()
    try:
        if do == "click":
            pag.click(float(action.get("x", 0)), float(action.get("y", 0)))
        elif do == "type":
            pag.write(str(action.get("text") or ""), interval=0.02)
        elif do == "key":
            pag.hotkey(*str(action.get("key") or "").split("+"))
        elif do == "scroll":
            pag.scroll(int(action.get("amount", 5)))
        elif do == "wait":
            time.sleep(float(action.get("seconds", 1)))
        elif do == "open_url":
            import webbrowser
            if not webbrowser.open(str(action.get("url") or "")):
                return {"ok": False, "detail": "No browser accepted the link."}
        else:
            return {"ok": False, "detail": f"unknown action {do!r}"}
        return {"ok": True, "detail": f"performed {do}"}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "detail": str(e)[:200]}


def describe_action(action: dict) -> str:
    do = str(action.get("do") or "")
    if do == "click":
        return f"click at ({action.get('x')}, {action.get('y')})"
    if do == "type":
        return f"type: {(action.get('text') or '')[:80]!r}"
    if do == "key":
        return f"press keys: {action.get('key')}"
    if do == "scroll":
        return f"scroll {action.get('amount', 5)}"
    if do == "wait":
        return f"wait {action.get('seconds', 1)}s"
    if do == "open_url":
        return f"open URL {action.get('url')}"
    return do


# ── macros (mini-DSL stored per user) ──────────────────────────────────────
# Steps separated by ';' — e.g. "open_url https://x ; wait 2 ; type hello ; key enter"

_STEP_RES = [
    ("open_url", re.compile(r"^open_url\s+(\S+)$", re.I)),
    ("wait", re.compile(r"^wait\s+([\d.]+)$", re.I)),
    ("click", re.compile(r"^click\s+(\d+(?:\.\d+)?)[,\s]+(\d+(?:\.\d+)?)$", re.I)),
    ("type", re.compile(r"^type\s+(.+)$", re.I)),
    ("key", re.compile(r"^key\s+(.+)$", re.I)),
    ("scroll", re.compile(r"^scroll\s+(-?\d+)$", re.I)),
]


def parse_macro_steps(text: str) -> list[dict]:
    steps = []
    for raw in (text or "").split(";"):
        s = raw.strip()
        if not s:
            continue
        matched = False
        for kind, rx in _STEP_RES:
            m = rx.match(s)
            if not m:
                continue
            matched = True
            if kind == "click":
                steps.append({"do": "click", "x": float(m.group(1)), "y": float(m.group(2))})
            elif kind == "wait":
                steps.append({"do": "wait", "seconds": float(m.group(1))})
            elif kind == "open_url":
                steps.append({"do": "open_url", "url": m.group(1)})
            elif kind == "scroll":
                steps.append({"do": "scroll", "amount": int(m.group(1))})
            elif kind == "type":
                steps.append({"do": "type", "text": m.group(1)})
            elif kind == "key":
                steps.append({"do": "key", "key": m.group(2) if False else m.group(1)})
            break
        if not matched:
            steps.append({"do": "unknown", "raw": s})
    return steps


def load_macros() -> dict:
    try:
        return json.loads(MACROS_FILE.read_text(encoding="utf-8")) \
            if MACROS_FILE.exists() else {}
    except Exception:
        return {}


def save_macro(name: str, steps: list[dict]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    macros = load_macros()
    macros[name] = steps
    MACROS_FILE.write_text(json.dumps(macros, indent=2), encoding="utf-8")


def run_macro(steps: list[dict], delay_s: float = 0.4) -> dict:
    results = []
    for step in steps:
        if step.get("do") == "unknown":
            results.append({"step": step, "ok": False, "detail": "unknown step skipped"})
            continue
        results.append({"step": step, **perform(step)})
        time.sleep(delay_s)
    ok = sum(1 for r in results if r.get("ok"))
    return {"ok": ok > 0, "done": ok, "total": len(results), "results": results}


# ── workspaces (window listing; moving needs pygetwindow) ─────────────────

def list_windows(limit: int = 30) -> list[dict]:
    try:
        import pygetwindow as gw  # type: ignore

        out = []
        for w in gw.getAllWindows():
            if w.title:
                out.append({"title": w.title, "left": w.left, "top": w.top,
                            "width": w.width, "height": w.height})
            if len(out) >= limit:
                break
        return out
    except Exception:
        pass
    if sys.platform == "win32":
        try:
            r = subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 "Get-Process | Where-Object {$_.MainWindowTitle} | "
                 "Select-Object -First 30 ProcessName,MainWindowTitle | "
                 "ForEach-Object { \"$($_.ProcessName)|$($_.MainWindowTitle)\" }"],
                capture_output=True, text=True, timeout=30, **hidden_subprocess_kwargs())
            out = []
            for line in (r.stdout or "").splitlines():
                if "|" in line:
                    name, title = line.split("|", 1)
                    out.append({"app": name.strip(), "title": title.strip()})
            return out
        except Exception:
            return []
    return []


def _monitor_count() -> int:
    try:
        import ctypes

        return max(1, int(ctypes.windll.user32.GetSystemMetrics(80)))  # SM_CMONITORS
    except Exception:
        return 1


def arrange_windows(preset: str) -> dict:
    """Move windows into halves/quarters or tile every window in a grid.

    `tile` lays all windows out in a near-square grid across the primary
    display (multi-window tiling; per-monitor spans need pygetwindow coords).
    Needs pygetwindow; honest otherwise.
    """
    import math

    key = (preset or "").lower()
    presets = {"left": (0, 0, 0.5, 1.0), "right": (0.5, 0, 0.5, 1.0),
               "quarters": (0, 0, 0.5, 0.5)}
    if key != "tile" and key not in presets:
        return {"ok": False, "detail": f"unknown preset {preset!r} (left/right/quarters/tile)"}
    try:
        import pygetwindow as gw  # type: ignore
        import ctypes

        sw = ctypes.windll.user32.GetSystemMetrics(0)  # type: ignore[attr-defined]
        sh = ctypes.windll.user32.GetSystemMetrics(1)  # type: ignore[attr-defined]
        wins = [w for w in gw.getAllWindows() if w.title]
        if key == "tile":
            count = min(len(wins), 12)
            if count == 0:
                return {"ok": True, "detail": "no windows to tile"}
            cols = math.ceil(math.sqrt(count))
            rows = math.ceil(count / cols)
            cw, ch = sw // cols, sh // rows
            for i, w in enumerate(wins[:count]):
                w.moveTo(int((i % cols) * cw), int((i // cols) * ch))
                w.resizeTo(max(200, int(cw)), max(200, int(ch)))
            return {"ok": True, "detail": f"tiled {count} windows in a {cols}x{rows} grid "
                                         f"across {_monitor_count()} monitor(s) (primary display)"}
        frac = presets[key]
        for i, w in enumerate(wins[:4]):
            fx, fy, fw, fh = frac
            if key == "quarters":
                fx, fy = (fx, fy) if i % 2 == 0 else (0.5, 0.5 if i > 1 else 0)
            w.moveTo(int(sw * fx), int(sh * fy))
            w.resizeTo(max(200, int(sw * fw)), max(200, int(sh * fh)))
        return {"ok": True, "detail": f"arranged {min(4, len(wins))} windows ({key})"}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "detail": f"window arranging unavailable ({e}); "
                                       "pip install pygetwindow"}


def hands_capabilities() -> dict:
    return {"pyautogui": _pyautogui() is not None,
            "pygetwindow": _has_pygetwindow(),
            "browser": bool(shutil.which("chrome") or shutil.which("google-chrome"))}


def _has_pygetwindow() -> bool:
    try:
        import pygetwindow  # noqa: F401
        return True
    except Exception:
        return False
