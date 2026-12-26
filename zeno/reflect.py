"""Execution reflection: verify physical postconditions after an action.

An action reporting success is a claim, not a fact. These checks look at
the world (files, processes, ports, URLs) so callers can attach a verified
flag to their results — the same discipline the Connect gateway applies to
phone command results.
"""
from __future__ import annotations

import os
import socket
import sys
from pathlib import Path


def _result(check, ok: bool, detail: str = "") -> dict:
    return {"check": check, "ok": bool(ok), "detail": detail}


def _pid_running(pid: int) -> bool:
    if pid <= 0:
        return False
    if sys.platform == "win32":
        # A process handle is signalled when it exits. A zero-length wait
        # checks liveness without launching tasklist or parsing localized output.
        import _winapi

        try:
            handle = _winapi.OpenProcess(_winapi.SYNCHRONIZE, False, pid)
            try:
                return _winapi.WaitForSingleObject(handle, 0) == _winapi.WAIT_TIMEOUT
            finally:
                _winapi.CloseHandle(handle)
        except (OSError, OverflowError):
            return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def check_one(check: dict) -> dict:
    kind = str(check.get("kind") or "")
    try:
        if kind == "file_exists":
            p = Path(check["path"]).expanduser()
            return _result(check, p.is_file(), str(p))
        if kind == "file_missing":
            p = Path(check["path"]).expanduser()
            return _result(check, not p.exists(), str(p))
        if kind == "dir_exists":
            p = Path(check["path"]).expanduser()
            return _result(check, p.is_dir(), str(p))
        if kind == "file_contains":
            p = Path(check["path"]).expanduser()
            if not p.is_file():
                return _result(check, False, "not a file")
            text = p.read_text(encoding="utf-8", errors="replace")[:1_000_000]
            return _result(check, str(check["text"]) in text)
        if kind == "process_running":
            pid = int(check["pid"])
            return _result(check, _pid_running(pid), f"pid {pid}")
        if kind == "port_open":
            host = str(check.get("host") or "127.0.0.1")
            port = int(check["port"])
            with socket.create_connection((host, port), timeout=2):
                return _result(check, True, f"{host}:{port}")
        if kind == "url_status":
            import urllib.error
            import urllib.request
            expect = int(check.get("expect") or 200)
            req = urllib.request.Request(str(check["url"]), method="HEAD")
            try:
                with urllib.request.urlopen(req, timeout=5) as resp:
                    return _result(check, resp.status == expect, f"HTTP {resp.status}")
            except urllib.error.HTTPError as error:
                return _result(check, error.code == expect, f"HTTP {error.code}")
        return _result(check, False, f"unknown check kind: {kind or '(empty)'}")
    except (KeyError, TypeError, ValueError, OSError) as error:
        return _result(check, False, str(error)[:200])


def verify_expectations(checks) -> dict:
    """Run every check; ok only when all pass."""
    results = [check_one(c) for c in (checks or [])]
    return {"ok": all(r["ok"] for r in results), "results": results}
