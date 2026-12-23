"""Opt-in Windows foreground usage. Store daily executable names and totals only."""
from __future__ import annotations

import ctypes
from ctypes import wintypes
from datetime import datetime, timedelta
from pathlib import PureWindowsPath
import sqlite3
import sys
import threading
import time

INTERVAL_SECONDS = 5
IDLE_LIMIT_MS = 120_000


class _LastInput(ctypes.Structure):
    _fields_ = (("size", wintypes.UINT), ("tick", wintypes.DWORD))


def windows_sample() -> tuple[str, int] | None:
    if sys.platform != "win32":
        return None
    user = ctypes.WinDLL("user32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    user.GetForegroundWindow.restype = wintypes.HWND
    user.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
    kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel.QueryFullProcessImageNameW.argtypes = (
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD))
    user.GetLastInputInfo.argtypes = (ctypes.POINTER(_LastInput),)
    kernel.GetTickCount.restype = wintypes.DWORD
    info = _LastInput(ctypes.sizeof(_LastInput), 0)
    if not user.GetLastInputInfo(ctypes.byref(info)):
        return None
    idle_ms = (kernel.GetTickCount() - info.tick) & 0xffffffff
    if idle_ms >= IDLE_LIMIT_MS:
        return None
    pid = wintypes.DWORD()
    if not user.GetWindowThreadProcessId(user.GetForegroundWindow(), ctypes.byref(pid)):
        return None
    handle = kernel.OpenProcess(0x1000, False, pid.value)
    if not handle:
        return None
    try:
        size = wintypes.DWORD(2048)
        buffer = ctypes.create_unicode_buffer(size.value)
        if not kernel.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
            return None
        return PureWindowsPath(buffer.value).name, idle_ms
    finally:
        kernel.CloseHandle(handle)


def poll(memory, stop: threading.Event, sample=windows_sample) -> None:
    while not stop.wait(INTERVAL_SECONDS):
        try:
            if not memory.app_usage_enabled():
                continue
            current = sample()
            if current and current[1] < IDLE_LIMIT_MS:
                moment = datetime.now()
                memory.record_app_usage(current[0], moment.date().isoformat(),
                    int(time.time() // INTERVAL_SECONDS), INTERVAL_SECONDS,
                    (moment.date() - timedelta(days=30)).isoformat())
        except (OSError, RuntimeError, sqlite3.Error):
            continue


def today(memory) -> dict:
    return {"enabled": memory.app_usage_enabled(), "available": sys.platform == "win32",
            "apps": memory.app_usage_for(datetime.now().date().isoformat())}


def describe_today(memory) -> str:
    summary = today(memory)
    if not summary["available"]:
        return "App usage tracking is available on Windows."
    if not summary["apps"]:
        return ("No active app time recorded today." if summary["enabled"]
                else "App usage tracking is off. You can enable it in Workspace → Desktop.")
    lines = ["Active app time today (estimated):"]
    for row in summary["apps"]:
        mins, seconds = divmod(row["seconds"], 60)
        duration = f"{mins}m {seconds}s" if mins else f"{seconds}s"
        lines.append(f"- {row['app']} · {duration}")
    return "\n".join(lines)

