"""Explicit integrations. All modifications require a fresh, bound inbox review."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time
from urllib.parse import urlsplit

import requests

from . import config
from .actions import ActionResult
from .local_secret import protect, reveal

# Only exact WinGet package IDs are permitted. No arbitrary shell commands.
GAMES = {"OpenTTD": "OpenTTD.OpenTTD", "0 A.D.": "WildfireGames.0AD",
         "SuperTuxKart": "SuperTuxKart.SuperTuxKart", "Warzone 2100": "Warzone2100Project.Warzone2100"}


def _winget(game, update=False):
    if game not in GAMES:
        raise ValueError("Select a game from the supported list.")
    path = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft/WindowsApps/winget.exe"
    if not path.is_absolute() or not path.is_file():
        raise ValueError("Install Windows App Installer for WinGet first.")
    args = ["upgrade", "--silent", "--version", update] if update else ["list"]
    return subprocess.run([str(path), *args, "--source", "winget", "--exact", "--id", GAMES[game],
                           "--disable-interactivity"], timeout=600 if update else 35, capture_output=True,
                          encoding="utf8", errors="replace", **config.hidden_subprocess_kwargs())


def version(game):
    output = _winget(game)
    if output.returncode & 0xffffffff == 0x8a150014:
        raise ValueError("WinGet didn't find an installed copy of " + game + ".")
    if output.returncode:
        raise ValueError("Could not verify this game. Check WinGet and the installed package.")
    for line in output.stdout.splitlines():
        fields = line.split()
        if GAMES[game] not in fields:
            continue
        tail = fields[fields.index(GAMES[game])+1:]
        if tail and tail[-1].casefold() == "winget":
            tail.pop()
        if len(tail) in (1,2) and all(re.fullmatch(r"[0-9][a-zA-Z0-9.+_-]{0,47}", v) for v in tail):
            return tail
    raise ValueError("WinGet did not report an unambiguous version.")


def _printer_file(memory):
    return memory.db_path.parent / "octoprint.dat"


def printer_url(url):
    if not isinstance(url, str) or len(url)>240:
        raise ValueError("Enter the OctoPrint server URL.")
    parsed = urlsplit(url)
    if (not parsed.hostname or parsed.username is not None or parsed.password is not None
            or parsed.query or parsed.fragment or parsed.path not in ("", "/")
            or not re.fullmatch(r"[a-zA-Z0-9.:\[\]-]+", parsed.netloc)):
        raise ValueError("Enter just the server URL, without credentials or a path.")
    if parsed.scheme != "https":
        if parsed.scheme != "http" or parsed.hostname not in ("127.0.0.1", "localhost", "::1"):
            raise ValueError("Use HTTPS or a local loopback connection to protect the API key.")
    if parsed.port == 0:
        raise ValueError("Invalid port.")
    return url.rstrip("/")


def configure(memory, url, token):
    url = printer_url(url.strip())
    if not isinstance(token, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{8,200}", token):
        raise ValueError("Enter the API key from OctoPrint.")
    blob = protect(json.dumps([url, token]).encode())
    from tempfile import NamedTemporaryFile
    dest = _printer_file(memory)
    with NamedTemporaryFile(dir=dest.parent, delete=False) as tmp:
        tmp.write(blob)
    Path(tmp.name).replace(dest)


def _printer(memory, pause=False):
    path = _printer_file(memory)
    if not path.is_file():
        raise ValueError("Open Extensions and connect OctoPrint first.")
    url, token = json.loads(reveal(path.read_bytes()))
    with requests.Session() as session:
        session.trust_env = False
        r = session.request("POST" if pause else "GET", printer_url(url)+"/api/job",
                           headers={"X-Api-Key":token}, allow_redirects=False, timeout=(4,8),
                           json={"command":"pause","action":"pause"} if pause else None)
        if pause:
            if r.status_code != 204:
                raise ValueError("The printer did not confirm the request. Check OctoPrint.")
            return
        if r.status_code != 200:
            raise ValueError("Printer unavailable. Check its address, API key and job permissions.")
        data = r.json()
        state = data.get("state")
        if state not in {"Operational","Printing","Paused","Pausing","Cancelling","Resuming","Starting",
                         "Offline","Error","Finishing","Closed","Connecting","Detecting baudrate"}:
            raise ValueError("OctoPrint returned an unknown job state.")
        progress = (data.get("progress") or {}).get("completion")
        stamp = hashlib.sha256(json.dumps([url,token,(data.get("job") or {}).get("file")],
                                         sort_keys=True).encode()).hexdigest()
        return state, progress, stamp, (data.get("job") or {}).get("file") or {}


def check(brain, key, game="", request=False):
    if key == "printer":
        state, progress, stamp, file = _printer(brain.memory)
        detail = "OctoPrint · " + state
        if type(progress) in (float,int) and 0 <= progress <= 100:
            detail += f" · {progress:.1f}%"
        if request:
            if state != "Printing" or not file.get("path") or not isinstance(progress,(float,int)):
                raise ValueError("There isn't a verified active print to pause.")
            from .app_reads import clean
            detail = f"Pause print {clean(file['path'])} at {progress:.1f}%"
            args = dict(stamp=stamp, progress=progress)
    elif key == "games":
        versions = version(game)
        detail = game + " · " + " → ".join(versions)
        if request:
            if len(versions) != 2:
                raise ValueError("WinGet did not report an update.")
            detail = "Upgrade via WinGet · " + detail
            args = dict(game=game, versions=versions)
        elif len(versions) == 1:
            detail += " · no newer version reported"
    else:
        raise ValueError("Unknown device.")
    if request:
        return brain._request_approval("device_plugin", detail, dict(plugin=key, expires=time.time()+300, **args))
    return ActionResult(detail, "done")


def execute(memory, payload):
    from .extensions import enabled
    key = payload.get("plugin")
    if not enabled(memory, key) or not time.time() < payload.get("expires", 0) <= time.time()+301:
        return ActionResult("Extension disabled or approval expired. Request a fresh check.", "failed")
    started = False
    try:
        if key == "printer":
            state, progress, stamp, file = _printer(memory)
            if (state != "Printing" or stamp != payload["stamp"] or not file.get("path")
                    or not payload["progress"] <= progress <= 100):
                raise ValueError
            started = True
            _printer(memory, True)
            if _printer(memory)[0] != "Paused":
                return ActionResult("Pause requested. Check the printer before retrying.", "partial")
            return ActionResult("OctoPrint confirms the printer is paused.", "done")
        if key == "games":
            game = payload["game"]
            before = version(game)
            if before != payload["versions"] or len(before) != 2:
                raise ValueError
            # Pin the reviewed target. Never silently jump to another version.
            started = True
            output = _winget(game, update=before[1])
            if output.returncode or version(game)[0] != before[1]:
                return ActionResult("I couldn't confirm the upgrade. Check WinGet before retrying.", "partial")
            return ActionResult(f"{game} is now at {before[1]}.", "done")
    except Exception:
        if started:
            return ActionResult("The change could not be verified. Check the device before retrying.", "partial")
    return ActionResult("The target changed or could not be verified. No change requested.", "failed")
