"""Deterministic phone-command intents parsed from phone chat text.

Deliberately narrow: a command only matches with an explicit phone anchor
("open WhatsApp on my phone", "ring my phone") or a phone-only noun
(flashlight), so ordinary PC chat is never hijacked into phone control.
Anything matched here still passes the gateway policy (control tier) and
the Brain approval queue before anything executes on the phone.
"""
from __future__ import annotations

import re
from urllib.parse import urlparse

_LAUNCH = re.compile(
    r"^(?:please\s+)?(?:open|launch|start)\s+(.+?)\s+on\s+(?:my|the|this)\s+phone$",
    re.IGNORECASE)
_RING = re.compile(r"^(?:please\s+)?(?:ring|find)\s+(?:my|the)\s+phone$", re.IGNORECASE)
_FLASHLIGHT = re.compile(
    r"^(?:please\s+)?(?:(?:turn|switch)\s+(?:the\s+)?flashlight|flashlight)\s+(on|off)$",
    re.IGNORECASE)
_VOLUME = re.compile(
    r"^(?:please\s+)?(?:set|turn)\s+(?:the\s+)?volume\s+to\s+(\d{1,3})"
    r"(?:\s+on\s+(?:my|the|this)\s+phone)?$", re.IGNORECASE)
_URL = re.compile(
    r"^(?:please\s+)?(?:open|launch|visit)\s+(https?://\S+?)"
    r"(?:\s+on\s+(?:my|the|this)\s+phone)?$", re.IGNORECASE)


def parse_phone_command(text: str):
    """Return (action, params) or None when the text is ordinary chat."""
    cleaned = " ".join(str(text or "").strip().split()).rstrip(".!?").strip()
    if not cleaned or len(cleaned) > 200:
        return None

    m = _URL.match(cleaned)
    if m:
        url = m.group(1).rstrip(".!?")
        parsed = urlparse(url)
        if parsed.scheme in ("http", "https") and parsed.netloc:
            return "open_url", {"url": url}
        return None

    m = _LAUNCH.match(cleaned)
    if m:
        app = m.group(1).strip().strip("\"'").strip()
        if app and len(app) <= 60 and "/" not in app and ":" not in app \
                and app.lower() not in ("the", "my", "phone", "a", "an"):
            return "launch_app", {"app_name": app}
        return None

    if _RING.match(cleaned):
        return "ring_phone", {}

    m = _FLASHLIGHT.match(cleaned)
    if m:
        return ("flashlight_on" if m.group(1).lower() == "on" else "flashlight_off"), {}

    m = _VOLUME.match(cleaned)
    if m:
        level = int(m.group(1))
        return ("volume_set", {"level": level}) if 0 <= level <= 100 else None

    return None
