"""Server-side capability policy for Zeno Connect.

The phone *declares* capabilities at pairing; the PC never trusts the
declaration. Every PC->phone command is gated here by the device's grant
tier (stored server-side) and, for write-class commands, by an explicit
approval that the PC side must have obtained through the Brain/dashboard
approval flow before calling the gateway.
"""
from __future__ import annotations

TIER_RANK = {"chat": 0, "control": 1, "dangerous": 2}

# action -> (minimum tier, requires approval, required params)
# Write/destructive and privacy-invasive actions need the `dangerous`
# grant tier on top of PC approval; read-only device info does not.
COMMANDS: dict[str, tuple[str, bool, tuple[str, ...]]] = {
    "get_device_info": ("control", False, ()),
    "get_battery": ("control", False, ()),
    "volume_get": ("control", False, ()),
    "file_list": ("control", True, ("path",)),
    "launch_app": ("control", True, ("app_name",)),
    "open_url": ("control", True, ("url",)),
    "volume_set": ("control", True, ("level",)),
    "flashlight_on": ("control", True, ()),
    "flashlight_off": ("control", True, ()),
    "file_read": ("control", True, ("path",)),
    "file_write": ("dangerous", True, ("path", "content")),
    "file_delete": ("dangerous", True, ("path",)),
    "ui_dump": ("control", True, ()),
    "ui_tap": ("dangerous", True, ("x", "y")),
    "ui_swipe": ("dangerous", True, ("x1", "y1", "x2", "y2")),
    "ui_type": ("dangerous", True, ("text",)),
    "clipboard_get": ("control", True, ()),
    "clipboard_set": ("dangerous", True, ("text",)),
    "ring_phone": ("control", True, ()),
    "media_control": ("control", True, ("action",)),
    "capture_screen": ("dangerous", True, ()),
    "take_photo": ("dangerous", True, ()),
}


def authorize(device_tier: str, action: str, approval_granted: bool = False):
    """Return (allowed, reason)."""
    spec = COMMANDS.get(action)
    if spec is None:
        return False, f"unknown command: {action}"
    min_tier, needs_approval, _ = spec
    if TIER_RANK.get(device_tier, -1) < TIER_RANK[min_tier]:
        return False, f"device tier '{device_tier}' cannot run '{action}' (needs '{min_tier}')"
    if needs_approval and not approval_granted:
        return False, f"'{action}' needs PC approval first"
    return True, ""


_INT_PARAMS = {"level", "x", "y", "x1", "y1", "x2", "y2"}


def coerce_params(action: str, params: dict | None) -> dict:
    """Validate/coerce known numeric params (dashboard JSON may send strings)."""
    clean = dict(params or {})
    for key in _INT_PARAMS & clean.keys():
        value = clean[key]
        if isinstance(value, bool):
            raise ValueError(f"parameter '{key}' must be a number")
        if isinstance(value, str) and value.strip().lstrip("-").isdigit():
            clean[key] = int(value)
        elif isinstance(value, (int, float)):
            clean[key] = int(value)
        else:
            raise ValueError(f"parameter '{key}' must be a number")
    if action == "volume_set" and "level" in clean and not 0 <= clean["level"] <= 100:
        raise ValueError("volume level must be between 0 and 100")
    return clean


def missing_params(action: str, params: dict) -> list[str]:
    spec = COMMANDS.get(action)
    if spec is None:
        return [action]
    missing = []
    for p in spec[2]:
        if p not in params or params.get(p) is None:
            missing.append(p)
        elif params.get(p) == "" and not (action == "file_list" and p == "path"):
            missing.append(p)  # "" path on file_list legitimately means sandbox root
    return missing
