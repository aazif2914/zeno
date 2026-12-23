"""Named project launch lists and conversation snapshots."""
from __future__ import annotations

import json
import os
import secrets
import subprocess
import sys
import threading
import time
from pathlib import Path
from tempfile import NamedTemporaryFile
from subprocess import Popen as launch_browser

MAX_SNAPSHOTS = 50
MAX_TARGETS = 12
_STORE_LOCK = threading.RLock()


def normalize_targets(kind: str, raw) -> list[str]:
    from .studio import APP_TARGETS, website

    if not isinstance(raw, list) or len(raw) > MAX_TARGETS:
        raise ValueError(f"Save up to {MAX_TARGETS} {kind} per project.")
    result = []
    for item in raw:
        if not isinstance(item, str) or not item.strip() or len(item) > 512:
            raise ValueError(f"Check the saved {kind} values.")
        value = item.strip()
        if kind == "tabs":
            value = website(value)
        elif kind == "apps" and value.casefold() in APP_TARGETS:
            value = value.casefold()
        else:
            path = Path(value).expanduser()
            if (not path.is_absolute() or str(path).startswith(("\\\\", "//"))
                    or any(ord(char) < 32 for char in value)
                    or (kind == "apps" and path.suffix.lower() != ".exe")):
                raise ValueError("Use absolute local folder paths, supported app names, or local .exe paths.")
            value = str(path)
        if value not in result:
            result.append(value)
    return result


def store_for(memory):
    if str(memory.db_path) == ":memory:":
        raise ValueError("FlowState requires a file-backed workspace.")
    return FlowStateStore(memory.db_path.parent / "flowstate.json")


def launch_snapshot(record: dict, memory) -> dict:
    from . import workstation

    targets = {kind: normalize_targets(kind, record.get(kind, [])) for kind in ("folders", "apps", "tabs")}
    results = []
    thread = record.get("active_thread_id")
    if record.get("restore_thread", True) and type(thread) is int:
        restored = memory.set_active_conversation(thread)
        results.append({"kind": "conversation", "target": str(thread), "ok": restored,
                        "detail": "Conversation restored" if restored else "Saved conversation no longer exists"})
    for kind, items in targets.items():
        if kind == "tabs" and items and record.get("tab_window"):
            from .browser_profile import chrome_executable

            executable = chrome_executable()
            try:
                if not executable:
                    raise OSError("Chrome or Edge was not found. Choose Default browser in the setup.")
                launch_browser([executable, "--new-window", *items])
                result = {"ok": True, "detail": "Tab requested in the new browser window"}
            except OSError as error:
                result = {"ok": False, "detail": str(error)}
            results.extend({"kind": kind, "target": target, **result} for target in items)
            continue
        for target in items:
            try:
                if kind == "tabs":
                    result = workstation.open_url(target, new_tab=True)
                elif kind == "folders":
                    path = Path(target)
                    if not path.is_dir():
                        raise OSError("Folder is missing or unavailable")
                    if os.name == "nt":
                        os.startfile(str(path))
                    else:
                        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(path)])
                    result = {"ok": True, "detail": "Folder handed to the system file manager"}
                elif Path(target).is_absolute() and not Path(target).is_file():
                    raise OSError("App executable is missing")
                else:
                    result = workstation.open_app(target)
            except (OSError, ValueError) as error:
                result = {"ok": False, "detail": str(error)}
            results.append({"kind": kind, "target": target, "ok": bool(result["ok"]), "detail": result["detail"]})
    done = sum(row["ok"] for row in results)
    status = "done" if done and done == len(results) else "partial" if done else "failed"
    return {"status": status, "results": results,
            "detail": f"{done} of {len(results)} items handed off or restored.",
            "thread_id": thread if any(row["kind"] == "conversation" and row["ok"] for row in results) else None}


def capture_snapshot(memory=None, *, profile: str = "", group_ids=(),
                     connect_online=(), processes=()) -> dict:
    thread_id = 0
    if memory is not None:
        try:
            thread_id = int(memory.active_conversation() or 0)
        except Exception:
            thread_id = 0
    return {
        "captured_at": time.time(),
        "profile": str(profile or ""),
        "active_thread_id": thread_id,
        "group_ids": [str(g) for g in group_ids],
        "connect_online": [str(d) for d in connect_online],
        "processes": [str(p)[:80] for p in list(processes)[:50]],
    }


class FlowStateStore:
    def __init__(self, path: Path | None = None):
        self.path = path
        self.lock = _STORE_LOCK
        self.snapshots = self._load()

    def _load(self) -> dict:
        if self.path is None:
            return {}
        try:
            with self.path.open(encoding="utf-8") as fh:
                raw = json.loads(fh.read(2_000_000))
        except (OSError, ValueError):
            return {}
        if not isinstance(raw, dict):
            return {}
        out = {}
        for name, rec in list(raw.items())[:MAX_SNAPSHOTS]:
            if isinstance(rec, dict):
                out[str(name)[:60]] = {
                    "captured_at": float(rec.get("captured_at") or 0)
                    if str(rec.get("captured_at") or "").replace(".", "", 1).isdigit() else 0.0,
                    "profile": str(rec.get("profile") or "")[:80],
                    "active_thread_id": int(rec["active_thread_id"])
                    if str(rec.get("active_thread_id") or "").lstrip("-").isdigit() else 0,
                    "group_ids": [str(g)[:64] for g in (rec.get("group_ids") or [])][:64]
                    if isinstance(rec.get("group_ids"), list) else [],
                    "connect_online": [str(d)[:64] for d in (rec.get("connect_online") or [])][:32]
                    if isinstance(rec.get("connect_online"), list) else [],
                    "processes": [str(p)[:80] for p in (rec.get("processes") or [])][:50]
                    if isinstance(rec.get("processes"), list) else [],
                }
                saved = out[str(name)[:60]]
                saved.update({kind: rec.get(kind, []) for kind in ("folders", "apps", "tabs")})
                saved["restore_thread"] = rec.get("restore_thread", True) is True
                saved["tab_window"] = rec.get("tab_window") is True
        return out

    def _save(self) -> None:
        if self.path is None:
            return
        folder = self.path.parent
        folder.mkdir(parents=True, exist_ok=True)
        tmp = NamedTemporaryFile("w", encoding="utf-8", dir=folder, delete=False)
        staged = Path(tmp.name)
        try:
            with tmp:
                json.dump(self.snapshots, tmp, ensure_ascii=False)
            staged.replace(self.path)
        finally:
            staged.unlink(missing_ok=True)

    def save(self, name: str, state: dict, *, overwrite: bool = True) -> dict:
        clean = " ".join(str(name or "").split())[:60]
        if not clean:
            raise ValueError("snapshot name is required")
        record = {
            "captured_at": float(state.get("captured_at") or time.time()),
            "profile": str(state.get("profile") or "")[:80],
            "active_thread_id": int(state.get("active_thread_id") or 0),
            "group_ids": [str(g)[:64] for g in state.get("group_ids") or []],
            "connect_online": [str(d)[:64] for d in state.get("connect_online") or []],
            "processes": [str(p)[:80] for p in (state.get("processes") or [])][:50],
            **{kind: normalize_targets(kind, state.get(kind, [])) for kind in ("folders", "apps", "tabs")},
            "restore_thread": state.get("restore_thread", True) is True,
            "tab_window": state.get("tab_window") is True,
        }
        with self.lock:
            if self.path is not None:
                self.snapshots = self._load()
            if clean in self.snapshots and not overwrite:
                raise ValueError("That setup already exists. Select it to edit or choose another name.")
            if clean not in self.snapshots and len(self.snapshots) >= MAX_SNAPSHOTS:
                raise ValueError("snapshot store is full; delete one first")
            self.snapshots[clean] = record
            self._save()
            return {"name": clean, **record}

    def get(self, name: str) -> dict | None:
        with self.lock:
            if self.path is not None:
                self.snapshots = self._load()
            rec = self.snapshots.get(" ".join(str(name or "").split())[:60])
            return dict(rec) if rec else None

    def list_names(self) -> list[str]:
        with self.lock:
            if self.path is not None:
                self.snapshots = self._load()
            return sorted(self.snapshots.keys())

    def list(self) -> list[dict]:
        with self.lock:
            if self.path is not None:
                self.snapshots = self._load()
            return [{"name": name, **record} for name, record in sorted(self.snapshots.items())]

    def delete(self, name: str) -> bool:
        with self.lock:
            if self.path is not None:
                self.snapshots = self._load()
            key = " ".join(str(name or "").split())[:60]
            if key not in self.snapshots:
                return False
            del self.snapshots[key]
            self._save()
            return True

    def restore(self, name: str, memory=None) -> dict:
        """Re-apply a snapshot: re-activate its conversation thread when the
        memory still has it. Returns (snapshot, applied-detail)."""
        rec = self.get(name)
        if rec is None:
            raise KeyError(name)
        detail = "snapshot loaded (no memory to restore into)"
        applied = False
        if memory is not None:
            thread_id = int(rec["active_thread_id"] or 0)
            if memory.get_thread(thread_id) is not None:
                if memory.set_active_conversation(thread_id):
                    detail = f"active conversation restored to thread #{thread_id}"
                    applied = True
            elif thread_id:
                detail = f"thread #{thread_id} no longer exists; skipped"
            else:
                detail = "snapshot had no active thread"
        return {"snapshot": rec, "detail": detail, "applied": applied}


def new_snapshot_id() -> str:
    return secrets.token_hex(4)
