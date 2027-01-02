"""Phase A — workstation basics: apps, files, clipboard, system, reminders,
weather, media keys, cleanup. All original, stdlib-first; platform extras
degrade honestly when a tool is missing.
"""
from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

from .config import hidden_subprocess_kwargs, DATA_DIR

REMINDERS_FILE = DATA_DIR / "reminders.json"
_reminder_lock = threading.RLock()


# ── apps ───────────────────────────────────────────────────────────────────

APP_ALIASES = {
    "notepad": "notepad", "calculator": "calc", "calc": "calc",
    "paint": "mspaint", "explorer": "explorer", "chrome": "chrome",
    "code": "code", "vscode": "code", "spotify": "spotify",
    "terminal": "wt", "powershell": "powershell", "cmd": "cmd",
    "wordpad": "write", "snipping": "snippingtool",
}


def open_app(name: str) -> dict:
    """Launch an app by name/alias/path. Returns {ok, detail}."""
    target = (name or "").strip()
    if not target:
        return {"ok": False, "detail": "no app name given"}
    alias = APP_ALIASES.get(target.lower(), target)
    try:
        if sys.platform == "win32":
            # startfile handles .exe, documents and shell apps uniformly.
            os.startfile(alias)  # noqa: S606 - user's own requested app
            return {"ok": True, "detail": f"launched {alias}"}
        exe = shutil.which(alias) or alias
        subprocess.Popen([exe], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return {"ok": True, "detail": f"launched {alias}"}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "detail": f"could not launch {target!r}: {e}"}


def _chrome_user_data_dir() -> Path:
    if sys.platform == "win32":
        local = os.environ.get("LOCALAPPDATA", "")
        return Path(local) / "Google" / "Chrome" / "User Data"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "Google" / "Chrome"
    return Path.home() / ".config" / "google-chrome"


def _chrome_executable() -> str:
    if sys.platform == "win32":
        for candidate in (
            Path(os.environ.get("PROGRAMFILES", "")) / "Google" / "Chrome" / "Application" / "chrome.exe",
            Path(os.environ.get("PROGRAMFILES(X86)", "")) / "Google" / "Chrome" / "Application" / "chrome.exe",
            Path(os.environ.get("LOCALAPPDATA", "")) / "Google" / "Chrome" / "Application" / "chrome.exe",
        ):
            if candidate.is_file():
                return str(candidate)
        return shutil.which("chrome") or shutil.which("chrome.exe") or "chrome.exe"
    return shutil.which("google-chrome") or shutil.which("chromium") or "google-chrome"


def open_chrome_profile(profile_query: str = "") -> dict:
    """Open Chrome, optionally targeting a named profile from Local State."""
    query = re.sub(r"\b(?:profile|account)\b", "", (profile_query or "").strip(), flags=re.I).strip(" .,'\"")
    if not query:
        return open_app("chrome")
    state_file = _chrome_user_data_dir() / "Local State"
    matched_dir = ""
    matched_name = ""
    available: list[str] = []
    try:
        if state_file.is_file():
            info = json.loads(state_file.read_text(encoding="utf-8")).get("profile", {}).get("info_cache", {})
            q_low = query.lower()
            for folder, meta in info.items():
                if not isinstance(meta, dict):
                    continue
                labels = [str(meta.get(k) or "").strip() for k in ("name", "shortcut_name", "gaia_name", "user_name")]
                display = next((x for x in labels if x), folder)
                available.append(display)
                if q_low == folder.lower() or any(q_low == x.lower() for x in labels if x):
                    matched_dir, matched_name = folder, display
                    break
                if any(q_low in x.lower() for x in labels if x):
                    matched_dir, matched_name = folder, display
    except Exception:
        pass
    if not matched_dir:
        avail_hint = f" Available profiles: {', '.join(available[:8])}." if available else ""
        return {"ok": False, "detail": f"couldn't find a Chrome profile matching {query!r}.{avail_hint}"}
    exe = _chrome_executable()
    try:
        subprocess.Popen(
            [exe, f"--profile-directory={matched_dir}"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            **hidden_subprocess_kwargs(),
        )
        return {"ok": True, "detail": f"opened Chrome with the {matched_name} profile"}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "detail": f"could not launch Chrome profile {matched_name!r}: {e}"}


SEARCH_SITES = {
    "youtube": ("https://www.youtube.com/results?search_query={q}", "https://www.youtube.com"),
    "google": ("https://www.google.com/search?q={q}", "https://www.google.com"),
    "amazon": ("https://www.amazon.com/s?k={q}", "https://www.amazon.com"),
    "github": ("https://github.com/search?q={q}&type=repositories", "https://github.com"),
}


def open_url(url: str, *, new_tab: bool = False) -> dict:
    """Open a URL in the default browser. Returns {ok, detail, url}."""
    import webbrowser

    target = (url or "").strip()
    if not target:
        return {"ok": False, "detail": "no URL given", "url": ""}
    try:
        ok = bool(webbrowser.open_new_tab(target) if new_tab else webbrowser.open(target))
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "detail": f"could not open browser: {e}", "url": target}
    return {"ok": bool(ok), "detail": f"opened {target}" if ok else "browser did not open",
            "url": target}


def open_search(site: str, query: str = "") -> dict:
    """Open a search-results page (or the site home page) in the default browser."""
    from urllib.parse import quote_plus

    key = (site or "").strip().lower()
    if key not in SEARCH_SITES:
        return {"ok": False, "detail": f"unknown site {site!r}", "url": ""}
    template, home = SEARCH_SITES[key]
    q = (query or "").strip()
    url = template.format(q=quote_plus(q)) if q else home
    result = open_url(url)
    result["site"] = key
    result["query"] = q
    return result


def list_processes(limit: int = 25) -> list[dict]:
    """Running processes (Windows tasklist / POSIX ps), best-effort parse."""
    try:
        if sys.platform == "win32":
            r = subprocess.run(["tasklist", "/FO", "CSV", "/NH"],
                               capture_output=True, text=True, timeout=30, **hidden_subprocess_kwargs())
            out = []
            for line in (r.stdout or "").splitlines():
                parts = [p.strip('"') for p in line.split('","')]
                if len(parts) >= 2:
                    out.append({"name": parts[0], "pid": parts[1]})
                if len(out) >= limit:
                    break
            return out
        r = subprocess.run(["ps", "-eo", "pid,comm"], capture_output=True,
                           text=True, timeout=30, **hidden_subprocess_kwargs())
        out = []
        for line in (r.stdout or "").splitlines()[1:]:
            bits = line.split(None, 1)
            if len(bits) == 2:
                out.append({"pid": bits[0], "name": bits[1]})
            if len(out) >= limit:
                break
        return out
    except Exception:
        return []


def kill_process(name_or_pid: str) -> dict:
    """Kill by pid (or exact image name on Windows). Caller gates this."""
    target = str(name_or_pid).strip()
    if not target:
        return {"ok": False, "detail": "no pid/name given"}
    try:
        if sys.platform == "win32":
            args = ["taskkill", "/PID", target] if target.isdigit() \
                else ["taskkill", "/IM", target, "/F"]
            r = subprocess.run(args, capture_output=True, text=True, timeout=30, **hidden_subprocess_kwargs())
        else:
            args = ["kill", target] if target.isdigit() else ["pkill", "-f", target]
            r = subprocess.run(args, capture_output=True, text=True, timeout=30, **hidden_subprocess_kwargs())
        ok = r.returncode == 0
        return {"ok": ok, "detail": (r.stdout or r.stderr or "").strip()[:200]}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "detail": str(e)[:200]}


# ── files ──────────────────────────────────────────────────────────────────

def list_files(path: str, limit: int = 30) -> dict:
    p = Path(path).expanduser()
    if not p.exists():
        return {"ok": False, "detail": f"not found: {p}"}
    if p.is_file():
        return {"ok": True, "items": [{"name": p.name, "size": p.stat().st_size}]}
    items = []
    for child in sorted(p.iterdir(), key=lambda c: c.name.lower())[:limit]:
        st = child.stat()
        items.append({"name": child.name, "dir": child.is_dir(), "size": st.st_size})
    return {"ok": True, "items": items}


def search_files(root: str, query: str, limit: int = 20) -> list[str]:
    p = Path(root).expanduser()
    if not p.exists():
        return []
    q = query.lower()
    hits = []
    for f in p.rglob("*"):
        if q in f.name.lower():
            hits.append(str(f))
            if len(hits) >= limit:
                break
    return hits


def _recycle_path(path: Path) -> Path:
    trash = DATA_DIR / "trash"
    trash.mkdir(parents=True, exist_ok=True)
    dest = trash / f"{int(time.time())}_{path.name}"
    shutil.move(str(path), str(dest))
    return dest


UNDO_FILE = DATA_DIR / "undo.json"


def _record_undo(entry: dict) -> None:
    try:
        hist = json.loads(UNDO_FILE.read_text(encoding="utf-8")) if UNDO_FILE.exists() else []
    except (OSError, ValueError):
        hist = []
    hist.append(entry)
    UNDO_FILE.parent.mkdir(parents=True, exist_ok=True)
    UNDO_FILE.write_text(json.dumps(hist[-20:], indent=2), encoding="utf-8")


def move_to_trash(path: str) -> dict:
    """Move a file/folder to ZENO trash (data/trash) — never hard-delete."""
    p = Path(path).expanduser()
    if not p.exists():
        return {"ok": False, "detail": f"not found: {p}"}
    if p.resolve() == Path.home().resolve() or str(p) in ("/", "\\"):
        return {"ok": False, "detail": "refusing to trash a root/home directory"}
    dest = _recycle_path(p)
    _record_undo({"action": "trash", "from": str(p), "to": str(dest), "at": time.time()})
    return {"ok": True, "detail": f"moved to {dest} (undo with `undo`)"}


def _undo_backup_dir() -> Path:
    folder = DATA_DIR / "undo-backup"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def undoable_move(src: str, dst: str) -> dict:
    """Move with an undo record and a verified postcondition."""
    from .reflect import verify_expectations
    s, d = Path(src).expanduser(), Path(dst).expanduser()
    if not s.exists():
        return {"ok": False, "detail": f"not found: {s}"}
    if d.exists():
        return {"ok": False, "detail": f"destination exists: {d}"}
    d.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(s), str(d))
    _record_undo({"action": "move", "from": str(s), "to": str(d), "at": time.time()})
    verified = verify_expectations([
        {"kind": "file_missing", "path": str(s)},
        {"kind": "dir_exists" if d.is_dir() else "file_exists", "path": str(d)},
    ])["ok"]
    return {"ok": True, "detail": f"moved {s} -> {d} (undo with `undo`)",
            "verified": verified}


def undoable_write(path: str, content) -> dict:
    """Write a file, backing up previous content so `undo` can restore it."""
    p = Path(path).expanduser()
    existed = p.is_file()
    backup = ""
    if existed:
        backup_path = _undo_backup_dir() / f"{int(time.time() * 1000)}_{p.name}.bak"
        shutil.copy2(p, backup_path)
        backup = str(backup_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    data = content.encode("utf-8") if isinstance(content, str) else bytes(content)
    p.write_bytes(data)
    _record_undo({"action": "write", "path": str(p), "backup": backup,
                  "existed": existed, "at": time.time()})
    try:
        verified = p.read_bytes() == data
    except OSError:
        verified = False
    return {"ok": True, "detail": f"wrote {p} (undo with `undo`)",
            "verified": verified}


def undoable_delete(path: str) -> dict:
    """Delete via the trash (undoable) — never a hard unlink through here."""
    p = Path(path).expanduser()
    if not p.exists():
        return {"ok": False, "detail": f"not found: {p}"}
    if p.resolve() == Path.home().resolve() or str(p) in ("/", "\\"):
        return {"ok": False, "detail": "refusing to delete a root/home directory"}
    dest = _recycle_path(p)
    _record_undo({"action": "delete", "from": str(p), "to": str(dest), "at": time.time()})
    return {"ok": True, "detail": f"deleted {p} (undo with `undo`)",
            "verified": not p.exists() and dest.exists()}


def undo_last() -> dict:
    """Undo the most recent recorded action (trash, delete, move, or write)."""
    try:
        hist = json.loads(UNDO_FILE.read_text(encoding="utf-8")) if UNDO_FILE.exists() else []
    except (OSError, ValueError):
        hist = []
    while hist:
        entry = hist.pop()
        UNDO_FILE.write_text(json.dumps(hist, indent=2), encoding="utf-8")
        if entry.get("action") == "write":
            target = Path(entry.get("path") or "")
            backup = Path(entry.get("backup") or "")
            if entry.get("existed"):
                if backup.is_file():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(backup, target)
                    return {"ok": True, "detail": f"restored previous content of {target}"}
                return {"ok": False,
                        "detail": f"backup missing; cannot undo write to {target}"}
            target.unlink(missing_ok=True)
            return {"ok": True, "detail": f"removed created file {target}"}
        src, dst = Path(entry.get("to") or ""), Path(entry.get("from") or "")
        if src.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))
            return {"ok": True, "detail": f"restored {dst}"}
    return {"ok": False, "detail": "nothing to undo"}


def read_text_file(path: str, max_chars: int = 4000) -> dict:
    p = Path(path).expanduser()
    if not p.is_file():
        return {"ok": False, "detail": f"no such file: {p}"}
    try:
        return {"ok": True, "text": p.read_text(encoding="utf-8", errors="replace")[:max_chars]}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "detail": str(e)[:200]}


# ── clipboard ──────────────────────────────────────────────────────────────

def clipboard_get() -> str:
    try:
        if sys.platform == "win32":
            r = subprocess.run(["powershell", "-NoProfile", "-Command",
                                "Get-Clipboard -Raw"], capture_output=True,
                               text=True, timeout=20, **hidden_subprocess_kwargs())
            return r.stdout or ""
        if sys.platform == "darwin":
            r = subprocess.run(["pbpaste"], capture_output=True, text=True, timeout=15, **hidden_subprocess_kwargs())
            return r.stdout or ""
        for tool in ("xclip", "wl-paste"):
            if shutil.which(tool):
                args = [tool, "-selection", "clipboard", "-o"] if tool == "xclip" else [tool]
                r = subprocess.run(args, capture_output=True, text=True, timeout=15, **hidden_subprocess_kwargs())
                return r.stdout or ""
    except Exception:
        pass
    return ""


def clipboard_set(text: str) -> bool:
    try:
        if sys.platform == "win32":
            tmp = DATA_DIR / "_clip.txt"
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            tmp.write_text(text, encoding="utf-8")
            r = subprocess.run(["powershell", "-NoProfile", "-Command",
                                f"Get-Content -Raw '{tmp}' | Set-Clipboard"],
                               capture_output=True, timeout=20, **hidden_subprocess_kwargs())
            return r.returncode == 0
        if sys.platform == "darwin":
            r = subprocess.run(["pbcopy"], input=text.encode(), timeout=15, **hidden_subprocess_kwargs())
            return r.returncode == 0
        if shutil.which("xclip"):
            r = subprocess.run(["xclip", "-selection", "clipboard"],
                               input=text.encode(), timeout=15, **hidden_subprocess_kwargs())
            return r.returncode == 0
        if shutil.which("wl-copy"):
            r = subprocess.run(["wl-copy"], input=text.encode(), timeout=15, **hidden_subprocess_kwargs())
            return r.returncode == 0
    except Exception:
        pass
    return False


# ── system status / settings / volume ──────────────────────────────────────

def _windows_battery_status() -> str:
    import ctypes
    from ctypes import wintypes

    class PowerStatus(ctypes.Structure):
        _fields_ = [
            ("ac_line", ctypes.c_ubyte),
            ("flag", ctypes.c_ubyte),
            ("percent", ctypes.c_ubyte),
            ("saver", ctypes.c_ubyte),
            ("lifetime", wintypes.DWORD),
            ("full_lifetime", wintypes.DWORD),
        ]

    status = PowerStatus()
    try:
        read_power = ctypes.WinDLL("kernel32").GetSystemPowerStatus
        read_power.argtypes = (ctypes.POINTER(PowerStatus),)
        read_power.restype = wintypes.BOOL
        if not read_power(ctypes.byref(status)):
            return "unknown"
    except (AttributeError, OSError):
        return "unknown"

    if status.flag & 128 or status.percent > 100:
        return "unknown"

    # Keep the existing Win32_Battery status-code:percent format.
    if status.flag & 8:
        code = next((charging for flag, charging in ((4, 9), (2, 8), (1, 7))
                     if status.flag & flag), 6)
    elif status.percent == 100:
        code = 3
    elif status.flag & 4:
        code = 5
    elif status.flag & 2:
        code = 4
    else:
        code = {0: 1, 1: 2}.get(status.ac_line, 11)
    return f"{code}:{status.percent}"


def system_status(include_battery: bool = True) -> dict:
    try:
        disk = shutil.disk_usage(str(Path.home()))
    except OSError:
        disk = None
    mem = {"total": None, "used_pct": None}
    if sys.platform == "win32":
        try:
            import ctypes

            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong),
                            ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong),
                            ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong),
                            ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong),
                            ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

            ms = MEMORYSTATUSEX()
            ms.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms)):  # type: ignore[attr-defined]
                mem = {"total_mb": ms.ullTotalPhys // (1024 * 1024),
                       "used_pct": ms.dwMemoryLoad}
        except Exception:
            pass
    battery = _windows_battery_status() if include_battery and sys.platform == "win32" else "unknown"
    # platform.platform() can launch cmd.exe on a cold Windows dashboard.
    if sys.platform == "win32":
        version = sys.getwindowsversion()
        platform_label = f"Windows {version.major}.{version.minor} (build {version.build})"
    else:
        platform_label = platform.platform()
    return {"platform": platform_label, "python": sys.version.split()[0],
            "cpu_count": os.cpu_count(),
            "disk_total_gb": round(disk.total / 1e9, 1) if disk else None,
            "disk_free_gb": round(disk.free / 1e9, 1) if disk else None,
            "memory": mem, "battery": battery}


def open_settings(page: str = "") -> dict:
    try:
        if sys.platform == "win32":
            target = "ms-settings:" + page if page else "ms-settings:"
            os.startfile(target)  # noqa: S606
            return {"ok": True, "detail": f"opened {target}"}
        if sys.platform == "darwin":
            subprocess.Popen(["open", "x-apple.systempreferences:" + page])
            return {"ok": True, "detail": "opened System Settings"}
        return {"ok": False, "detail": "settings pages are Windows/macOS; "
                                        "Linux: use your desktop Settings app"}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "detail": str(e)[:200]}


def set_volume(level: int | None = None, mute: bool | None = None) -> dict:
    if sys.platform != "win32":
        return {"ok": False, "detail": "volume control is Windows-only here; "
                                        "macOS/Linux use system controls"}
    try:
        parts = []
        if level is not None:
            parts.append(f"(New-Object -ComObject WScript.Shell).SendKeys([char]175)")
            # Precise level via CoreAudio COM is wordy; use steps from current guess.
            steps = max(0, min(50, round(level / 2)))
            script = ("$w=New-Object -ComObject WScript.Shell;"
                      + "".join("$w.SendKeys([char]174);" for _ in range(50))
                      + "".join("$w.SendKeys([char]175);" for _ in range(steps)))
            r = subprocess.run(["powershell", "-NoProfile", "-Command", script],
                               capture_output=True, timeout=30, **hidden_subprocess_kwargs())
            return {"ok": r.returncode == 0, "detail": f"volume steps={steps} (approx {level}%)"}
        if mute is not None:
            key = "[char]173" if mute else "[char]175"
            script = f"(New-Object -ComObject WScript.Shell).SendKeys({key})"
            r = subprocess.run(["powershell", "-NoProfile", "-Command", script],
                               capture_output=True, timeout=30, **hidden_subprocess_kwargs())
            return {"ok": r.returncode == 0, "detail": "muted" if mute else "unmuted"}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "detail": str(e)[:200]}
    return {"ok": False, "detail": "give a level 0-100 or mute on/off"}


def media_key(action: str) -> dict:
    """Play/pause/next/prev/stop via Windows media keys."""
    keys = {"playpause": 179, "play": 179, "pause": 179, "next": 176,
            "prev": 177, "previous": 177, "stop": 178}
    vk = keys.get((action or "").lower())
    if vk is None:
        return {"ok": False, "detail": f"unknown media action {action!r}"}
    if sys.platform != "win32":
        return {"ok": False, "detail": "media keys are Windows-only here"}
    try:
        import ctypes
        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        user32.keybd_event(vk, 0, 0, 0)
        user32.keybd_event(vk, 0, 2, 0)  # KEYEVENTF_KEYUP
        return {"ok": True, "detail": f"media {action} sent"}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "detail": str(e)[:200]}


def open_with_default_player(path: str) -> dict:
    p = Path(path).expanduser()
    if not p.exists():
        return {"ok": False, "detail": f"not found: {p}"}
    for player in ("mpv", "vlc", "ffplay"):
        exe = shutil.which(player)
        if exe:
            args = [exe, str(p)] if player != "ffplay" else [exe, "-nodisp", "-autoexit", str(p)]
            subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return {"ok": True, "detail": f"playing via {player}"}
    try:
        if sys.platform == "win32":
            os.startfile(str(p))  # noqa: S606
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(p)])
        else:
            subprocess.Popen(["xdg-open", str(p)])
        return {"ok": True, "detail": "opened with default player"}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "detail": str(e)[:200]}


# ── reminders & timers ─────────────────────────────────────────────────────

def _reminders_path(data_dir: Path | None = None) -> Path:
    return Path(data_dir) / "reminders.json" if data_dir is not None else REMINDERS_FILE


def _load_reminders(data_dir: Path | None = None) -> list[dict]:
    path = _reminders_path(data_dir)
    try:
        items = json.loads(path.read_text(encoding="utf-8")) \
            if path.exists() else []
        for reminder in items:
            if "id" not in reminder:
                reminder["id"] = uuid.uuid5(uuid.NAMESPACE_OID, json.dumps(reminder, sort_keys=True)).hex
        return items
    except Exception:
        return []


def _save_reminders(items: list[dict], data_dir: Path | None = None) -> None:
    path = _reminders_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.with_suffix(f".{uuid.uuid4().hex}.tmp")
    try:
        pending.write_text(json.dumps(items, indent=2), encoding="utf-8")
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)


def add_reminder(text: str, due_in_seconds: float, *, data_dir: Path | None = None) -> dict:
    with _reminder_lock:
        items = _load_reminders(data_dir)
        item = {"text": text, "id": uuid.uuid4().hex, "due_at": time.time() + max(0, due_in_seconds),
                "created_at": time.time(), "done": False}
        items.append(item)
        _save_reminders(items, data_dir)
    return item


def due_reminders(now: float | None = None, *, data_dir: Path | None = None) -> list[dict]:
    now = time.time() if now is None else now
    return [r for r in _load_reminders(data_dir) if not r.get("done") and r["due_at"] <= now]


def mark_reminders_done(items: list[dict], *, data_dir: Path | None = None) -> None:
    ids = {r["id"] for r in items}
    with _reminder_lock:
        all_items = _load_reminders(data_dir)
        for item in all_items:
            if item["id"] in ids:
                item["done"] = True
        _save_reminders(all_items, data_dir)


def list_reminders(*, data_dir: Path | None = None) -> list[dict]:
    return sorted(_load_reminders(data_dir), key=lambda r: r["due_at"])


def parse_duration(text: str) -> float | None:
    """'10m', '1h30m', '45s', '2 hours' -> seconds (or None)."""
    t = (text or "").lower()
    total = 0.0
    found = False
    for num, unit in re.findall(r"(\d+(?:\.\d+)?)\s*(h|hr|hour|hours|m|min|mins|minute|minutes|s|sec|secs|second|seconds)?", t):
        if unit in ("h", "hr", "hour", "hours"):
            total += float(num) * 3600; found = True
        elif unit in ("m", "min", "mins", "minute", "minutes"):
            total += float(num) * 60; found = True
        elif unit in ("s", "sec", "secs", "second", "seconds"):
            total += float(num); found = True
        elif unit == "" and num:
            continue
    return total if found else None


# ── weather (Open-Meteo, free, no key) ──────────────────────────────────────

def weather(city: str = "") -> dict:
    import requests

    q = (city or "").strip()
    params = {"current_weather": "true", "forecast_days": "1"}
    if q:
        geo = requests.get("https://geocoding-api.open-meteo.com/v1/search",
                           params={"name": q, "count": "1"}, timeout=20)
        results = (geo.json() or {}).get("results") or []
        if not results:
            return {"ok": False, "detail": f"place not found: {q}"}
        lat, lon = results[0]["latitude"], results[0]["longitude"]
        params.update({"latitude": lat, "longitude": lon})
        place = results[0].get("name", q)
    else:
        params.update({"latitude": 13.08, "longitude": 80.27})  # Chennai default
        place = "Chennai (default — say a city to change)"
    r = requests.get("https://api.open-meteo.com/v1/forecast", params=params, timeout=20)
    r.raise_for_status()
    cur = (r.json() or {}).get("current_weather") or {}
    codes = {0: "clear", 1: "mostly clear", 2: "partly cloudy", 3: "overcast",
             45: "fog", 51: "light drizzle", 61: "light rain", 63: "rain",
             71: "snow", 80: "rain showers", 95: "thunderstorm"}
    return {"ok": True, "place": place, "temp_c": cur.get("temperature"),
            "wind_kmh": cur.get("windspeed"),
            "condition": codes.get(cur.get("weathercode"), "unknown")}


# ── cleanup (Phase A purge: list first, trash only via approval) ───────────

def find_cleanup_candidates(min_mb: float = 100.0, limit: int = 20) -> list[dict]:
    """Large files in home Downloads/Desktop + temp dir, biggest first."""
    import tempfile
    roots = [Path.home() / "Downloads", Path.home() / "Desktop",
             Path(tempfile.gettempdir())]
    found = []
    for root in roots:
        if not root.exists():
            continue
        for f in root.rglob("*"):
            try:
                if f.is_file() and f.stat().st_size >= min_mb * 1024 * 1024:
                    found.append({"path": str(f),
                                  "mb": round(f.stat().st_size / 1e6, 1)})
            except OSError:
                continue
    found.sort(key=lambda x: -x["mb"])
    return found[:limit]


# ── shell (approval-gated by caller) ────────────────────────────────────────

def run_shell(command: str, timeout: int = 120) -> dict:
    try:
        r = subprocess.run(command, shell=True, capture_output=True,
                           text=True, timeout=timeout, cwd=str(Path.home()))
        return {"ok": r.returncode == 0, "rc": r.returncode,
                "stdout": (r.stdout or "")[:3000], "stderr": (r.stderr or "")[:1000]}
    except subprocess.TimeoutExpired:
        return {"ok": False, "rc": -1, "stdout": "", "stderr": "timed out"}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "rc": -1, "stdout": "", "stderr": str(e)[:300]}


# ── process freeze/thaw, display, network, theme (Windows-first) ─────────────

def _find_pid(name_or_pid: str) -> int | None:
    target = str(name_or_pid or "").strip()
    if target.isdigit():
        return int(target)
    for p in list_processes(limit=200):
        if target.lower() in (p.get("name") or "").lower():
            return int(p["pid"])
    return None


def _suspend_pid(pid: int) -> bool:
    import ctypes

    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    handle = kernel32.OpenProcess(0x0800, False, pid)  # PROCESS_SUSPEND_RESUME
    if not handle:
        return False
    try:
        return bool(ctypes.windll.ntdll.NtSuspendProcess(handle) == 0)  # type: ignore[attr-defined]
    finally:
        kernel32.CloseHandle(handle)


def _resume_pid(pid: int) -> bool:
    import ctypes

    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    handle = kernel32.OpenProcess(0x0800, False, pid)
    if not handle:
        return False
    try:
        return bool(ctypes.windll.ntdll.NtResumeProcess(handle) == 0)  # type: ignore[attr-defined]
    finally:
        kernel32.CloseHandle(handle)


def freeze_process(name_or_pid: str) -> dict:
    """Suspend (freeze) a process without killing it. Windows only."""
    if sys.platform != "win32":
        return {"ok": False, "detail": "process freeze is Windows-only"}
    pid = _find_pid(name_or_pid)
    if pid is None:
        return {"ok": False, "detail": f"process not found: {name_or_pid}"}
    try:
        ok = _suspend_pid(pid)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "detail": str(e)[:200]}
    return {"ok": ok, "pid": pid, "detail": "frozen" if ok else "freeze failed (permissions?)"}


def thaw_process(name_or_pid: str) -> dict:
    """Resume a frozen process. Windows only."""
    if sys.platform != "win32":
        return {"ok": False, "detail": "process thaw is Windows-only"}
    pid = _find_pid(name_or_pid)
    if pid is None:
        return {"ok": False, "detail": f"process not found: {name_or_pid}"}
    try:
        ok = _resume_pid(pid)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "detail": str(e)[:200]}
    return {"ok": ok, "pid": pid, "detail": "resumed" if ok else "resume failed"}


def set_brightness(level: int) -> dict:
    """Set monitor brightness 0-100 via WMI (Windows, may need admin)."""
    if sys.platform != "win32":
        return {"ok": False, "detail": "brightness control is Windows-only"}
    level = max(0, min(100, int(level)))
    ps = (f"(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods)"
          f".WmiSetBrightness(1,{level})")
    r = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                       capture_output=True, text=True, timeout=30, **hidden_subprocess_kwargs())
    ok = r.returncode == 0
    return {"ok": ok, "level": level,
            "detail": "brightness set" if ok else ((r.stderr or r.stdout or "failed").strip()[:250])}


def wifi_set(on: bool) -> dict:
    """Disconnect/connect Wi-Fi via netsh (Windows)."""
    if sys.platform != "win32":
        return {"ok": False, "detail": "Wi-Fi control is Windows-only"}
    cmd = ["netsh", "wlan", "disconnect"] if not on else ["netsh", "wlan", "connect", "name=*"]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=30, **hidden_subprocess_kwargs())
    return {"ok": r.returncode == 0, "on": bool(on),
            "detail": ((r.stdout or "") + (r.stderr or "")).strip()[:250]}


def set_theme(dark: bool) -> dict:
    """Toggle Windows light/dark app theme for the current user."""
    if sys.platform != "win32":
        return {"ok": False, "detail": "theme control is Windows-only"}
    try:
        import winreg

        key = winreg.CreateKey(winreg.HKEY_CURRENT_USER,
                               r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize")
        winreg.SetValueEx(key, "AppsUseLightTheme", 0, winreg.REG_DWORD, 0 if dark else 1)
        winreg.SetValueEx(key, "SystemUsesLightTheme", 0, winreg.REG_DWORD, 0 if dark else 1)
        winreg.CloseKey(key)
        import ctypes

        ctypes.windll.user32.SendMessageTimeoutW(  # type: ignore[attr-defined]
            0xFFFF, 0x001A, 0, "ImmersiveColorSet", 0x0002, 5000, None)
        return {"ok": True, "detail": "dark theme on" if dark else "light theme on"}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "detail": str(e)[:250]}


# ── clipboard sentry (local heuristics; secrets are flagged, never echoed) ───

def clipboard_report(text: str) -> dict:
    t = text or ""
    urls = re.findall(r"https?://\S+", t)
    emails = re.findall(r"[\w.+-]+@[\w-]+\.[\w.]+", t)
    is_json = False
    try:
        json.loads(t)
        is_json = True
    except Exception:
        pass
    code_like = bool(re.search(r"(^|\n)\s*(def |class |import |function |const |let |var |#include)", t)) \
        or t.count("{") > 3 or "=>" in t
    secret_like = bool(re.search(r"(sk-[A-Za-z0-9]{8,}|AKIA[0-9A-Z]{12,}|(api[_-]?key|password|secret)\s*[:=]\s*\S+)", t, re.I))
    return {
        "chars": len(t), "lines": t.count("\n") + (1 if t else 0),
        "words": len(t.split()), "urls": urls[:5], "emails": emails[:5],
        "is_json": is_json, "code_like": code_like, "secret_like": secret_like,
        "summary": (f"{t.count(chr(10)) + 1} line(s), {len(t.split())} word(s)"
                    + (", JSON" if is_json else "") + (", code-like" if code_like else "")
                    + (f", {len(urls)} URL(s)" if urls else "")
                    + (" · WARNING: looks like it contains a secret — do not paste it into chat/tools" if secret_like else "")),
    }


# ── calendar (local JSON events) ─────────────────────────────────────────────

CALENDAR_FILE = DATA_DIR / "calendar.json"


def _load_calendar() -> list[dict]:
    try:
        return json.loads(CALENDAR_FILE.read_text(encoding="utf-8")) if CALENDAR_FILE.exists() else []
    except (OSError, ValueError):
        return []


def _save_calendar(events: list[dict]) -> None:
    CALENDAR_FILE.parent.mkdir(parents=True, exist_ok=True)
    CALENDAR_FILE.write_text(json.dumps(events, indent=2), encoding="utf-8")


def add_event(title: str, due_in_seconds: float) -> dict:
    title = (title or "").strip()
    if not title:
        return {"ok": False, "detail": "event title required"}
    with _reminder_lock:
        events = _load_calendar()
        ev = {"title": title, "due_at": time.time() + float(due_in_seconds)}
        events.append(ev)
        _save_calendar(events)
    return {"ok": True, "event": ev}


def list_events(upcoming_only: bool = True, limit: int = 20) -> list[dict]:
    now = time.time()
    events = sorted(_load_calendar(), key=lambda e: e.get("due_at", 0))
    if upcoming_only:
        events = [e for e in events if e.get("due_at", 0) >= now]
    return events[:limit]
