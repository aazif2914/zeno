"""Local projects, saved sequences and explicit clipboard snapshots."""
from __future__ import annotations

import json
import os
import re
import sys
import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from .actions import ActionResult
from . import workstation

APP_TARGETS = ("notepad", "calculator", "paint", "explorer", "chrome", "code", "spotify", "snipping")
TEMPLATES = {
    "start-work": ("Start work", ["open app code", "open site https://github.com", "system status"]),
    "scratchpad": ("Scratchpad", ["open app notepad", "open app calculator"]),
}
MAX_STEPS = 8


def label(value) -> str:
    if not isinstance(value, str):
        raise ValueError("Enter a name.")
    value = " ".join(value.split())
    if not 1 <= len(value) <= 60 or not value.isprintable():
        raise ValueError("Enter a name between 1 and 60 characters.")
    return value


def website(value: str) -> str:
    target = value.strip()
    try:
        link = urlsplit(target)
        valid = (link.scheme in ("https", "http") and link.hostname and not link.username
                 and not link.password and not any(c.isspace() or c in "\\" for c in target))
    except ValueError:
        valid = False
    if not valid or len(target) > 400:
        raise ValueError("Use a complete HTTP or HTTPS address without a login in the URL.")
    return target


def parse_sequence(raw) -> list[str]:
    if not isinstance(raw, (str, list)):
        raise ValueError("Enter one step per line.")
    lines = raw.splitlines() if isinstance(raw, str) else raw
    steps = []
    for line in lines:
        if not isinstance(line, str):
            raise ValueError("Each step must be text.")
        line = line.strip()
        low = line.lower()
        if not line:
            continue
        if low.startswith("open app ") and low[9:] in APP_TARGETS:
            steps.append(low)
        elif low.startswith("open site "):
            steps.append("open site " + website(line[10:]))
        elif low == "system status":
            steps.append(low)
        else:
            raise ValueError("Unsupported step. Use open app, open site, or system status.")
    if not 1 <= len(steps) <= MAX_STEPS:
        raise ValueError(f"Save between 1 and {MAX_STEPS} steps.")
    return steps


def request_sequence(memory, id: str) -> ActionResult:
    item = memory.workspace_item("sequence", id)
    if item is None:
        return ActionResult("That saved sequence no longer exists.", "failed")
    steps = parse_sequence(item["value"])
    detail = f"Run {item['name']}\n" + "\n".join(steps)
    _, approval = memory.request_action("workspace_sequence", detail, json.dumps({"steps": steps}))
    if not approval:
        return ActionResult("Zeno could not queue this sequence for approval.", "failed")
    return ActionResult(f"Approval #{approval} required to run {item['name']}.",
                        "waiting_approval", approval)


def run_sequence(raw) -> ActionResult:
    steps = parse_sequence(raw)
    results = []
    for index, step in enumerate(steps, 1):
        if step.startswith("open app "):
            result = workstation.open_app(step[9:])
        elif step.startswith("open site "):
            result = workstation.open_url(step[10:])
        else:
            status = workstation.system_status(include_battery=False)
            memory = status["memory"].get("used_pct")
            disk = status["disk_free_gb"]
            detail = f"Memory: {f'{memory}%' if memory is not None else 'unavailable'}; disk: {f'{disk} GB free' if disk is not None else 'unavailable'}."
            result = {"ok": True, "detail": detail}
        results.append(f"{index}. {result['detail']}")
        if not result["ok"]:
            results.append(f"Stopped after {index - 1} of {len(steps)} completed steps.")
            return ActionResult("\n".join(results), "partial" if index > 1 else "failed")
    return ActionResult("\n".join(results), "done")


def save_project(memory, name, location=None) -> dict:
    title = label(name)
    if location:
        folder = Path(str(location)).expanduser()
        if not folder.is_absolute() or not folder.is_dir():
            raise ValueError("Enter the absolute path to an existing local folder.")
        folder = folder.resolve()
    else:
        slug = re.sub(r"[^A-Za-z0-9_-]+", "-", title).strip("-")[:40] or "project"
        folder = memory.db_path.parent / "projects" / f"{slug}-{uuid.uuid4().hex[:8]}"
        folder.mkdir(parents=True, exist_ok=False)
    return memory.save_workspace_item("project", title, str(folder))


def project_files(item: dict) -> dict:
    folder = Path(item["value"])
    if not folder.is_dir():
        raise ValueError("This folder is no longer available.")
    entries = sorted(folder.iterdir(), key=lambda f: (not f.is_dir(), f.name.lower()))
    return {"path": str(folder), "files": [
        {"name": f.name, "directory": f.is_dir()} for f in entries[:80]
    ], "more": len(entries) > 80}


def open_folder(item: dict) -> None:
    folder = Path(item["value"])
    if not folder.is_dir():
        raise ValueError("This folder is no longer available.")
    if sys.platform == "win32":
        os.startfile(folder)
    else:
        import subprocess

        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(folder)])


def save_clip(memory) -> dict:
    text = workstation.clipboard_get()
    if not text.strip() or len(text) > 4000:
        raise ValueError("Copy 1–4,000 characters of plain text first.")
    credential = re.search(r"-----BEGIN |\b(?:gh[pousr]_|github_pat_|xox[baprs]-)", text, re.I)
    pin = re.fullmatch(r"\d{4,8}", text.strip())
    if workstation.clipboard_report(text)["secret_like"] or credential or pin:
        raise ValueError("The clipboard appears to contain a credential or code.")
    return memory.save_workspace_item("clip", time.strftime("%b %d · %H:%M"), text)


def summary(memory) -> dict:
    from .workstation import due_reminders

    jobs = {job["name"].removeprefix("cmd:workspace sequence "): job["local_time"]
            for job in memory.list_jobs() if job["name"].startswith("cmd:workspace sequence ")}
    return {"targets": list(APP_TARGETS), "sequence_times": jobs, "projects": memory.workspace_items("project"),
            "sequences": memory.workspace_items("sequence"),
            "aliases": memory.workspace_items("alias"),
            "clips": memory.workspace_items("clip"), "plugins": memory.workspace_items("plugin"),
            "templates": [{"id": key, "name": value[0], "steps": value[1]}
                          for key, value in TEMPLATES.items()],
            "pending": len(memory.pending_approvals()), "due": len(due_reminders())}
def foreground() -> dict:
    if sys.platform != "win32":
        return {"title": "", "detail": "Active window details are available on Windows."}
    import ctypes

    win = ctypes.windll.user32
    title = ctypes.create_unicode_buffer(512)
    win.GetWindowTextW(win.GetForegroundWindow(), title, len(title))
    return {"title": title.value, "detail": "" if title.value else "No active window title is available."}


def screen_preview() -> dict:
    from base64 import b64encode
    from io import BytesIO

    from PIL import Image
    from .screen import grab_png

    result = BytesIO()
    with Image.open(BytesIO(grab_png())) as image:
        image.thumbnail((1100, 720))
        image.convert("RGB").save(result, "JPEG", quality=84)
    return {"preview": b64encode(result.getvalue()).decode("ascii")}


def operate(memory, action: str, body: dict) -> dict:
    name, value = body.get("name"), body.get("value")
    id = str(body.get("id") or "")
    if action.startswith("sync/"):
        from .workspace_sync import operate as sync

        return sync(memory, action.split("/", 1)[1], body)
    if action == "plugin-sandbox":
        from .plugin_sandbox import prepare

        return prepare(memory, id, str(body.get("runtime") or ""))
    if action in ("plugin-install", "plugin-run"):
        from .workspace_plugins import install, prepare

        return install(memory, body) if action == "plugin-install" else prepare(memory, id)
    if action == "kasa-contact":
        from .kasa_devices import contact

        result = contact(str(value or ""))
        if not result["ok"]:
            raise ValueError(result["detail"])
        return result
    if action == "kasa-prepare":
        from .kasa_devices import installed, local_address

        address = local_address(value)
        wanted = body.get("on")
        if type(wanted) is not bool:
            raise ValueError("Choose on or off.")
        if not installed():
            raise ValueError("Install python-kasa in Zeno’s Python environment, or use Home Assistant.")
        _, approval = memory.request_action("kasa_switch", f"Set TP-Link device {address} {'on' if wanted else 'off'}",
                                           json.dumps({"address": address, "on": wanted}))
        if not approval:
            raise ValueError("Zeno could not request approval.")
        return {"message": f"Approval #{approval} required.", "approval_id": approval}
    if action == "project":
        return {"item": save_project(memory, name, value)}
    if action in ("project-files", "project-open"):
        item = memory.workspace_item("project", id)
        if item is None:
            raise ValueError("That project no longer exists.")
        if action == "project-files":
            return project_files(item)
        open_folder(item)
        return {"message": "Opened the project folder."}
    if action == "sequence":
        steps = parse_sequence(value)
        return {"item": memory.save_workspace_item("sequence", label(name), "\n".join(steps), id)}
    if action == "pack-import":
        if not isinstance(value, str) or len(value) > 6000:
            raise ValueError("Choose a Zeno sequence pack under 6 KB.")
        try:
            pack = json.loads(value)
        except ValueError:
            raise ValueError("This file is not a valid sequence pack.") from None
        if not isinstance(pack, dict) or pack.get("format") != "zeno-sequence-v1":
            raise ValueError("Choose a sequence pack exported from Zeno.")
        steps = parse_sequence(pack.get("steps"))
        return {"item": memory.save_workspace_item("sequence", label(pack.get("name")), "\n".join(steps))}
    if action == "appearance":
        if value not in ("original", "amber", "ice"):
            raise ValueError("Choose a supported palette.")
        current = memory.workspace_items("appearance")
        memory.save_workspace_item("appearance", "Palette", value, current[0]["id"] if current else "")
        return {"theme": value}
    if action == "template":
        recipe = TEMPLATES.get(id)
        if not recipe:
            raise ValueError("Choose a sequence template.")
        return {"item": memory.save_workspace_item("sequence", recipe[0], "\n".join(recipe[1]))}
    if action == "sequence-run":
        queued = request_sequence(memory, id)
        if queued.status != "waiting_approval":
            raise ValueError(str(queued))
        return {"message": str(queued), "approval_id": queued.approval_id}
    if action == "sequence-schedule":
        if memory.workspace_item("sequence", id) is None:
            raise ValueError("That sequence no longer exists.")
        if not isinstance(value, str) or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", value):
            raise ValueError("Choose a daily time.")
        command = f"workspace sequence {id}"
        job_id = memory.set_workspace_schedule(command, value)
        return {"job_id": job_id, "message": f"Zeno will request approval daily at {value}."}
    if action == "sequence-unschedule":
        memory.set_workspace_schedule(f"workspace sequence {id}", "")
        return {"message": "Daily approval request removed."}
    if action == "alias":
        if value not in APP_TARGETS:
            raise ValueError("Choose a supported app.")
        return {"item": memory.save_workspace_item("alias", label(name), value)}
    if action == "alias-open":
        alias = memory.workspace_item("alias", id)
        if not alias or alias["value"] not in APP_TARGETS:
            raise ValueError("That shortcut no longer exists.")
        report = workstation.open_app(alias["value"])
        if not report["ok"]:
            raise ValueError(report["detail"])
        return {"message": report["detail"]}
    if action == "browser-open":
        report = workstation.open_url(website(str(value or "")))
        if not report["ok"]:
            raise ValueError(report["detail"])
        return {"message": "Opened in your default browser."}
    if action == "clip-save":
        return {"item": save_clip(memory)}
    if action == "clip-copy":
        item = memory.workspace_item("clip", id)
        if not item:
            raise ValueError("That clip no longer exists.")
        if not workstation.clipboard_set(item["value"]):
            raise ValueError("Windows did not update the clipboard.")
        return {"message": "Copied to the clipboard."}
    if action == "remove":
        kind = body.get("kind")
        if kind not in ("project", "sequence", "alias", "clip", "plugin") or not memory.remove_workspace_item(kind, id):
            raise ValueError("That saved item no longer exists.")
        if kind == "sequence":
            memory.set_workspace_schedule(f"workspace sequence {id}", "")
        return {"message": "Removed from Workspace."}
    if action == "foreground":
        return foreground()
    if action == "capture":
        try:
            return screen_preview()
        except OSError as error:
            raise ValueError("The screen is unavailable in this session.") from error
    raise ValueError("Unknown workspace action.")
