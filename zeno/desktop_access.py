"""Inspect and invoke explicitly selected Windows accessibility buttons."""
from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import sys

from .config import hidden_subprocess_kwargs
from .private_text import mask_secrets

_RUNTIME_ID = re.compile(r"-?\d+(?:,-?\d+){0,15}")


def _call(mode: str, **payload) -> dict:
    if sys.platform != "win32":
        return {"ok": False, "detail": "Windows accessibility controls require Windows."}
    script = Path(__file__).with_name("uia_buttons.ps1")
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-File", str(script)],
            input=json.dumps({"mode": mode, **payload}), encoding="utf-8",
            capture_output=True, timeout=10, **hidden_subprocess_kwargs(),
        )
        response = json.loads(proc.stdout)
        if isinstance(response, dict):
            return response
    except (OSError, ValueError, subprocess.TimeoutExpired):
        pass
    return {"ok": False, "detail": "Windows could not read that control. Check that the app is open and responsive."}


def windows() -> dict:
    result = _call("windows")
    if result.get("ok"):
        for item in result["windows"]:
            item["title"] = mask_secrets(item["title"])
    return result


def buttons(hwnd: int) -> dict:
    if type(hwnd) is not int or not 0 < hwnd < 2**63:
        return {"ok": False, "detail": "Choose an open window first."}
    result = _call("buttons", hwnd=hwnd)
    if result.get("ok"):
        # Skip any label that would require redaction so previews and execution use the same title.
        result["buttons"] = [b for b in result["buttons"] if b["name"] == mask_secrets(b["name"])]
    return result


def button_target(hwnd: int, runtime_id: str) -> dict:
    if not isinstance(runtime_id, str) or not _RUNTIME_ID.fullmatch(runtime_id):
        return {"ok": False, "detail": "Choose a button from the displayed window."}
    result = buttons(hwnd)
    if not result.get("ok"):
        return result
    for item in result["buttons"]:
        if item["runtime_id"] == runtime_id:
            return {"ok": True, "target": {**item, "hwnd": hwnd, "pid": result["pid"]}}
    return {"ok": False, "detail": "That button changed. Refresh the window."}


def named_button(window: str, label: str) -> dict:
    listed = windows()
    if not listed.get("ok"):
        return listed
    matches = [item for item in listed["windows"] if window.casefold() in item["title"].casefold()]
    if len(matches) != 1:
        return {"ok": False, "detail": "Name one open window. Use Workspace → Desktop to see its title."}
    hwnd = matches[0]["hwnd"]
    listed = buttons(hwnd)
    if not listed.get("ok"):
        return listed
    matches = [item for item in listed["buttons"] if label.casefold() == item["name"].casefold()]
    if len(matches) != 1:
        return {"ok": False, "detail": "Name one available button exactly, or select it in Workspace → Desktop."}
    return {"ok": True, "target": {**matches[0], "hwnd": hwnd, "pid": listed["pid"]}}


def invoke(target: dict) -> dict:
    if sys.platform != "win32" or not isinstance(target, dict):
        return {"ok": False, "detail": "Windows accessibility controls require Windows."}
    hwnd, pid, runtime_id, name = (target.get(k) for k in ("hwnd", "pid", "runtime_id", "name"))
    if (type(hwnd) is not int or not 0 < hwnd < 2**63 or type(pid) is not int or pid <= 0
            or not isinstance(runtime_id, str) or not _RUNTIME_ID.fullmatch(runtime_id)
            or not isinstance(name, str) or not 0 < len(name) <= 160):
        return {"ok": False, "detail": "The approved button is no longer valid."}
    return _call("invoke", hwnd=hwnd, pid=pid, name=name, runtime_id=runtime_id)


def discover_controls(hwnd: int, *, query: str = "", max_items: int = 40) -> dict:
    """Read-only control discovery with secret filtering and duplicate-label ambiguity flags."""
    if type(hwnd) is not int or not 0 < hwnd < 2**63:
        return {"ok": False, "detail": "Choose an open window first."}
    listed = buttons(hwnd)
    if not listed.get("ok"):
        return listed
    q = str(query or "").strip().casefold()
    cap = max(1, min(int(max_items), 100)) if type(max_items) is int else 40
    raw = [b for b in (listed.get("buttons") or []) if isinstance(b, dict) and isinstance(b.get("name"), str)]
    counts: dict[str, int] = {}
    for item in raw:
        key = item["name"].strip().casefold()
        counts[key] = counts.get(key, 0) + 1
    scored: list[tuple[int, dict]] = []
    for item in raw:
        name = item["name"]
        low = name.strip().casefold()
        if q:
            if q == low:
                rank = 0
            elif low.startswith(q):
                rank = 1
            elif q in low:
                rank = 2
            else:
                continue
        else:
            rank = 0
        scored.append((rank, {
            "name": name,
            "runtime_id": item.get("runtime_id", ""),
            "ambiguous": counts.get(low, 0) > 1,
        }))
    scored.sort(key=lambda pair: (pair[0], pair[1]["name"].casefold()))
    controls = [entry for _, entry in scored[:cap]]
    return {"ok": True, "pid": listed.get("pid"), "controls": controls, "truncated": len(scored) > cap}

