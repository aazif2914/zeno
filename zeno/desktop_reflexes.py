"""Zero-LLM Windows desktop reflexes (zoom, scroll, desktop, volume, lock).

Provides instant (<150 ms) deterministic control for everyday spoken phrases
inspired by voice-first desktop demos, without touching an LLM or hijacking
questions like "how do I zoom in Photoshop?".
"""
from __future__ import annotations

import ctypes
import os
import re
from typing import Callable

_QUESTION_GUARD = re.compile(r"^(?:how|why|what|when|where|explain|can you explain|should i)\b", re.I)

REFLEX_PATTERNS: tuple[tuple[str, re.Pattern[str], str], ...] = (
    ("zoom_in", re.compile(r"^(?:please\s+)?zoom\s+in(?:\s+a\s+(?:bit|little(?:\s+bit)?))?[.!?]*$|^zoom\s+it\s+a\s+(?:bit|little(?:\s+bit)?)[.!?]*$", re.I), "Zoomed in."),
    ("zoom_out", re.compile(r"^(?:please\s+)?zoom\s+out(?:\s+a\s+(?:bit|little(?:\s+bit)?))?[.!?]*$", re.I), "Zoomed out."),
    ("zoom_reset", re.compile(r"^(?:please\s+)?reset\s+zoom[.!?]*$", re.I), "Zoom reset."),
    ("scroll_down", re.compile(r"^(?:please\s+)?scroll\s+down(?:\s+a\s+(?:bit|little))?[.!?]*$", re.I), "Scrolled down."),
    ("scroll_up", re.compile(r"^(?:please\s+)?scroll\s+up(?:\s+a\s+(?:bit|little))?[.!?]*$", re.I), "Scrolled up."),
    ("show_desktop", re.compile(r"^(?:please\s+)?(?:show\s+desktop|minimize\s+(?:all|everything))[.!?]*$", re.I), "Minimized all windows."),
    ("mute_toggle", re.compile(r"^(?:please\s+)?(?:mute|unmute)(?:\s+(?:audio|volume|sound|pc))?[.!?]*$", re.I), "Toggled mute."),
    ("volume_up", re.compile(r"^(?:please\s+)?(?:volume\s+up|louder|turn\s+(?:it|volume)\s+up)[.!?]*$", re.I), "Volume up."),
    ("volume_down", re.compile(r"^(?:please\s+)?(?:volume\s+down|quieter|turn\s+(?:it|volume)\s+down)[.!?]*$", re.I), "Volume down."),
    ("lock_pc", re.compile(r"^(?:please\s+)?lock\s+(?:my\s+)?(?:pc|computer|screen|laptop)[.!?]*$", re.I), "Locked the screen."),
)


def match_reflex(text: str) -> tuple[str, str] | None:
    """Return (reflex_id, spoken_confirmation) for high-confidence triggers, else None."""
    raw = (text or "").strip()
    if not raw or len(raw) > 64 or _QUESTION_GUARD.match(raw):
        return None
    for rid, pat, reply in REFLEX_PATTERNS:
        if pat.fullmatch(raw):
            return rid, reply
    return None


def _send_vk(vk: int, *, ctrl: bool = False, win: bool = False) -> bool:
    if os.name != "nt":
        return False
    user32 = ctypes.windll.user32
    key_up = 0x0002
    if ctrl:
        user32.keybd_event(0x11, 0, 0, 0)
    if win:
        user32.keybd_event(0x5B, 0, 0, 0)
    user32.keybd_event(vk, 0, 0, 0)
    user32.keybd_event(vk, 0, key_up, 0)
    if win:
        user32.keybd_event(0x5B, 0, key_up, 0)
    if ctrl:
        user32.keybd_event(0x11, 0, key_up, 0)
    return True


def _send_scroll(delta: int) -> bool:
    if os.name != "nt":
        return False
    ctypes.windll.user32.mouse_event(0x0800, 0, 0, delta, 0)
    return True


def execute_reflex(reflex_id: str, *, key_fn: Callable | None = None, scroll_fn: Callable | None = None, lock_fn: Callable | None = None) -> bool:
    """Execute one desktop reflex safely (pure mockable hooks for tests)."""
    kf = key_fn or _send_vk
    sf = scroll_fn or _send_scroll
    if reflex_id == "zoom_in":
        return bool(kf(0xBB, ctrl=True))  # Ctrl + =/+
    if reflex_id == "zoom_out":
        return bool(kf(0xBD, ctrl=True))  # Ctrl + -
    if reflex_id == "zoom_reset":
        return bool(kf(0x30, ctrl=True))  # Ctrl + 0
    if reflex_id == "scroll_down":
        return bool(sf(-480))
    if reflex_id == "scroll_up":
        return bool(sf(480))
    if reflex_id == "show_desktop":
        return bool(kf(0x44, win=True))   # Win + D
    if reflex_id == "mute_toggle":
        return bool(kf(0xAD))             # VK_VOLUME_MUTE
    if reflex_id == "volume_up":
        return bool(kf(0xAF))             # VK_VOLUME_UP
    if reflex_id == "volume_down":
        return bool(kf(0xAE))             # VK_VOLUME_DOWN
    if reflex_id == "lock_pc":
        if lock_fn is not None:
            return bool(lock_fn())
        if os.name != "nt":
            return False
        ctypes.windll.user32.LockWorkStation()
        return True
    return False
