"""Named project launch lists and conversation snapshots."""
from __future__ import annotations

import json
import os
import secrets
import subprocess
import sys
import threading
import time
from pathlib import Path, PureWindowsPath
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


def _safe_url_label(url: str) -> str:
    """Strip userinfo, matrix params, query strings and fragments to avoid leaking secrets."""
    from urllib.parse import urlsplit, urlunsplit
    from .private_text import mask_secrets

    raw = str(url or "").strip()
    if "\\" in raw or any(ord(c) < 32 or ord(c) == 127 for c in raw):
        return ""
    try:
        parts = urlsplit(raw)
        host = parts.hostname
        port = parts.port
    except ValueError:
        return ""
    if parts.scheme.casefold() not in ("http", "https") or not host:
        return ""
    host_fmt = f"[{host}]" if ":" in host else host
    netloc = f"{host_fmt}:{port}" if port is not None else host_fmt
    path = mask_secrets(parts.path.split(";", 1)[0])
    return urlunsplit((parts.scheme.casefold(), netloc, path, "", ""))


def _is_unsafe_local_path(value: str) -> bool:
    if "\x00" in value:
        return True
    s = value.strip()
    if s.startswith(("\\\\", "//")):
        return True
    norm = str(Path(s))
    if norm.startswith(("\\\\", "//")):
        return True
    drive, rest = os.path.splitdrive(norm)
    if drive and not rest.startswith(("\\", "/")):
        return True
    if not drive and os.name == "nt" and norm.startswith(("\\", "/")):
        return True
    return False


def preview_snapshot(
    record: dict,
    *,
    existing_tabs=(),
    running_apps=(),
    signed_out_hosts=(),
) -> dict:
    """Preview restore items without launching anything or leaking URL secrets."""
    from urllib.parse import urlsplit
    from .private_text import mask_secrets

    if not isinstance(record, dict):
        return {"items": [], "ready": 0, "already_open": 0, "missing": 0, "signed_out": 0}
    open_tabs = {u.casefold() for u in (_safe_url_label(t) for t in (existing_tabs or ())) if u}
    live_apps = {str(a).casefold() for a in (running_apps or ())}
    signed_out = {str(h).casefold() for h in (signed_out_hosts or ())}
    items = []
    for kind in ("folders", "documents", "apps", "tabs"):
        raw = record.get(kind) or []
        if not isinstance(raw, list):
            continue
        for entry in raw[:MAX_TARGETS]:
            if not isinstance(entry, str) or not entry.strip():
                continue
            val = entry.strip()
            if kind == "tabs":
                safe_t = _safe_url_label(val)
                if not safe_t:
                    items.append({"kind": kind, "target": "[invalid url]", "state": "missing"})
                    continue
                host = urlsplit(safe_t).hostname or ""
                if host.casefold() in signed_out:
                    state = "signed_out"
                elif safe_t.casefold() in open_tabs:
                    state = "already_open"
                else:
                    state = "ready"
                items.append({"kind": kind, "target": safe_t, "state": state})
            elif kind == "apps":
                if _is_unsafe_local_path(val):
                    state = "missing"
                elif val.casefold() in live_apps:
                    state = "already_open"
                else:
                    try:
                        p = Path(val)
                        # A saved Windows app path can also be previewed on a POSIX host.
                        if not p.is_absolute() and ".." in PureWindowsPath(val).parts:
                            state = "missing"
                        else:
                            state = "missing" if (p.is_absolute() and not p.is_file()) else "ready"
                    except OSError:
                        state = "missing"
                items.append({"kind": kind, "target": mask_secrets(val), "state": state})
            elif kind == "folders":
                if _is_unsafe_local_path(val):
                    state = "missing"
                else:
                    try:
                        p = Path(val)
                        state = "ready" if p.is_absolute() and p.is_dir() else "missing"
                    except OSError:
                        state = "missing"
                items.append({"kind": kind, "target": mask_secrets(val), "state": state})
            else:
                if _is_unsafe_local_path(val):
                    state = "missing"
                else:
                    try:
                        p = Path(val)
                        state = "ready" if p.is_absolute() and p.is_file() else "missing"
                    except OSError:
                        state = "missing"
                items.append({"kind": kind, "target": mask_secrets(val), "state": state})
    return {
        "items": items,
        "ready": sum(i["state"] == "ready" for i in items),
        "already_open": sum(i["state"] == "already_open" for i in items),
        "missing": sum(i["state"] == "missing" for i in items),
        "signed_out": sum(i["state"] == "signed_out" for i in items),
    }


def retry_failed(results: list[dict]) -> list[dict]:
    """Return only failed restore entries so retries never duplicate open windows or tabs."""
    return [dict(r) for r in (results or []) if isinstance(r, dict) and r.get("ok") is not True]


def find_relocated_document(
    saved_path: str,
    search_dir: str,
    *,
    expected_sha256: str = "",
    max_files: int = 200,
) -> dict:
    """Bounded, read-only local scan locating a renamed/moved document by exact SHA-256."""
    import hashlib
    import re
    import stat as stat_mod
    from .private_text import mask_secrets

    safe_saved = mask_secrets(str(saved_path or ""))
    if not isinstance(expected_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_sha256.strip().lower(), re.ASCII):
        return {"status": "missing", "saved_path": safe_saved, "path": None}
    if not isinstance(search_dir, str) or not search_dir.strip() or _is_unsafe_local_path(search_dir):
        return {"status": "missing", "saved_path": safe_saved, "path": None}
    want = expected_sha256.strip().lower()
    cap = max(1, min(int(max_files), 500)) if type(max_files) is int else 200
    try:
        base = Path(search_dir.strip())
        probe = base if base.is_absolute() else base.absolute()
        while True:
            if os.path.islink(probe) or (hasattr(probe, "is_junction") and probe.is_junction()):
                return {"status": "missing", "saved_path": safe_saved, "path": None}
            if probe.parent == probe:
                break
            probe = probe.parent
        base_res = base.resolve()
        if not base_res.is_dir():
            return {"status": "missing", "saved_path": safe_saved, "path": None}
    except (OSError, RuntimeError, ValueError):
        return {"status": "missing", "saved_path": safe_saved, "path": None}

    matches: list[Path] = []
    seen = 0
    for cur_dir, dirnames, filenames in os.walk(base_res, followlinks=False):
        dirnames[:] = [
            d for d in sorted(dirnames)
            if not os.path.islink(Path(cur_dir) / d)
            and not (hasattr(Path(cur_dir) / d, "is_junction") and (Path(cur_dir) / d).is_junction())
        ]
        for fname in sorted(filenames):
            if seen >= cap:
                break
            seen += 1
            cand = Path(cur_dir) / fname
            try:
                if os.path.islink(cand) or (hasattr(cand, "is_junction") and cand.is_junction()):
                    continue
                res = cand.resolve()
                if not res.is_relative_to(base_res):
                    continue
                init = res.lstat()
                if not stat_mod.S_ISREG(init.st_mode) or init.st_nlink != 1 or init.st_size > 1_048_576:
                    continue
                fd = os.open(res, os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0))
                try:
                    st = os.fstat(fd)
                    if not os.path.samestat(init, st) or not stat_mod.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_size > 1_048_576:
                        continue
                    with os.fdopen(fd, "rb", closefd=False) as fh:
                        data = fh.read(1_048_577)
                    fin = res.lstat()
                    if (
                        len(data) > 1_048_576
                        or not os.path.samestat(st, fin)
                        or fin.st_nlink != 1
                        or fin.st_mtime_ns != st.st_mtime_ns
                        or fin.st_size != len(data)
                    ):
                        continue
                finally:
                    os.close(fd)
                if hashlib.sha256(data).hexdigest() == want:
                    matches.append(res)
                    if len(matches) > 1:
                        return {"status": "ambiguous", "saved_path": safe_saved, "path": None}
            except (OSError, RuntimeError, ValueError):
                continue
        if seen >= cap:
            break
    if len(matches) == 1:
        return {"status": "found", "saved_path": safe_saved, "path": mask_secrets(str(matches[0]))}
    return {"status": "missing", "saved_path": safe_saved, "path": None}


def plan_restore(
    record: dict,
    *,
    existing_tabs=(),
    running_apps=(),
    signed_out_hosts=(),
    doc_hashes: dict | None = None,
    search_dir: str | None = None,
) -> dict:
    """Build an idempotent restore plan separating skips, reopens, sign-ins, and relocations."""
    prev = preview_snapshot(
        record,
        existing_tabs=existing_tabs,
        running_apps=running_apps,
        signed_out_hosts=signed_out_hosts,
    )
    skip_open: list[dict] = []
    reopen: list[dict] = []
    signin: list[dict] = []
    relocated: list[dict] = []
    missing: list[dict] = []
    hashes = doc_hashes if isinstance(doc_hashes, dict) else {}
    for item in prev["items"]:
        st = item["state"]
        if st == "already_open":
            skip_open.append(item)
        elif st == "signed_out":
            signin.append(item)
        elif st == "ready":
            reopen.append(item)
        elif item["kind"] == "documents" and search_dir and item["target"] in hashes:
            found = find_relocated_document(item["target"], search_dir, expected_sha256=hashes[item["target"]])
            if found["status"] == "found":
                relocated.append({**item, "candidate": found["path"], "status": "relocated"})
            else:
                missing.append({**item, "relocation": found["status"]})
        else:
            missing.append(item)
    return {
        "skip_already_open": skip_open,
        "reopen": reopen,
        "needs_signin": signin,
        "relocated_candidates": relocated,
        "missing": missing,
    }


def new_snapshot_id() -> str:
    return secrets.token_hex(4)
