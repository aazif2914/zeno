"""Per-profile Brand & Adaptive Style Profile (100% local, zero cloud).

Stored inside each workspace vault (``profile_data_dir() / "brand_profile.json"``)
so Business, School, and Trader profiles never leak org names, currencies, or
tone across each other. Transparent, editable, exportable, and resettable.
"""
from __future__ import annotations

import datetime
import json
import re
from pathlib import Path
from tempfile import NamedTemporaryFile

from . import config as _cfg

_PROFILE_FILE = "brand_profile.json"
_MAX_HISTORY = 50

ALLOWED_TONES = ("dry_wit", "direct", "warm", "formal")
ALLOWED_LENGTHS = ("concise", "balanced", "detailed")
ALLOWED_CURRENCIES = ("USD", "INR", "EUR", "GBP")
ALLOWED_PROACTIVE = ("quiet", "balanced", "proactive")

DEFAULT_ESCALATION_RULE = (
    "Never quote custom pricing or give legal, medical, or tax advice."
)


def default_profile() -> dict:
    return {
        "org_name": "",
        "audience": "",
        "offer": "",
        "tone": "warm",
        "reply_length": "balanced",
        "currency": "USD",
        "working_hours": "09:00-18:00",
        "signature": "",
        "proactive_level": "proactive",
        "escalation_rule": DEFAULT_ESCALATION_RULE,
        "adaptive_enabled": True,
        "history": [],
        "updated_at": "",
    }


def _target_dir(data_dir: Path | None = None) -> Path:
    if data_dir is not None:
        return Path(data_dir)
    try:
        from .profiles import profile_data_dir

        return profile_data_dir()
    except Exception:
        return _cfg.DATA_DIR


def _profile_path(data_dir: Path | None = None) -> Path:
    return _target_dir(data_dir) / _PROFILE_FILE


def _clean_updates(updates: dict) -> dict:
    out: dict = {}
    for key in ("org_name", "audience", "offer", "working_hours", "signature", "escalation_rule"):
        if key in updates and updates[key] is not None:
            out[key] = str(updates[key]).strip()[:240]
    if "tone" in updates and updates["tone"] is not None:
        val = str(updates["tone"]).strip().lower()
        if val not in ALLOWED_TONES:
            raise ValueError(f"Tone must be one of: {', '.join(ALLOWED_TONES)}.")
        out["tone"] = val
    if "reply_length" in updates and updates["reply_length"] is not None:
        val = str(updates["reply_length"]).strip().lower()
        if val not in ALLOWED_LENGTHS:
            raise ValueError(f"Reply length must be one of: {', '.join(ALLOWED_LENGTHS)}.")
        out["reply_length"] = val
    if "currency" in updates and updates["currency"] is not None:
        val = str(updates["currency"]).strip().upper()
        if val not in ALLOWED_CURRENCIES:
            raise ValueError(f"Currency must be one of: {', '.join(ALLOWED_CURRENCIES)}.")
        out["currency"] = val
    if "proactive_level" in updates and updates["proactive_level"] is not None:
        val = str(updates["proactive_level"]).strip().lower()
        if val not in ALLOWED_PROACTIVE:
            raise ValueError(f"Proactive level must be one of: {', '.join(ALLOWED_PROACTIVE)}.")
        out["proactive_level"] = val
    if "adaptive_enabled" in updates and updates["adaptive_enabled"] is not None:
        out["adaptive_enabled"] = bool(updates["adaptive_enabled"])
    return out


def _atomic_write(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as tmp:
        pending = Path(tmp.name)
        try:
            json.dump(payload, tmp, indent=2)
        except Exception:
            tmp.close()
            pending.unlink(missing_ok=True)
            raise
    try:
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)


def load_brand_profile(data_dir: Path | None = None) -> dict:
    """Return the active profile's Brand & Style settings (never throws)."""
    base = default_profile()
    path = _profile_path(data_dir)
    if not path.is_file():
        return base
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return base
    if not isinstance(raw, dict):
        return base
    for key in base:
        if key == "history":
            hist = raw.get("history")
            base["history"] = list(hist)[-_MAX_HISTORY:] if isinstance(hist, list) else []
        elif key == "adaptive_enabled" and isinstance(raw.get(key), bool):
            base[key] = raw[key]
        elif key in raw and raw[key] is not None:
            if key == "tone" and str(raw[key]).lower() not in ALLOWED_TONES:
                continue
            if key == "reply_length" and str(raw[key]).lower() not in ALLOWED_LENGTHS:
                continue
            if key == "currency" and str(raw[key]).upper() not in ALLOWED_CURRENCIES:
                continue
            if key == "proactive_level" and str(raw[key]).lower() not in ALLOWED_PROACTIVE:
                continue
            base[key] = str(raw[key]).strip()[:240]
    return base


def save_brand_profile(
    updates: dict,
    *,
    source: str = "ui",
    data_dir: Path | None = None,
) -> dict:
    """Validate, merge, log changes, and persist atomically."""
    current = load_brand_profile(data_dir)
    cleaned = _clean_updates(updates or {})
    now = datetime.datetime.now().isoformat(timespec="seconds")
    history = list(current.get("history") or [])
    for k, new_val in cleaned.items():
        old_val = current.get(k)
        if old_val != new_val:
            history.append({"at": now, "field": k, "from": old_val, "to": new_val, "source": source})
            current[k] = new_val
    current["history"] = history[-_MAX_HISTORY:]
    current["updated_at"] = now
    _atomic_write(_profile_path(data_dir), current)
    return current


def reset_brand_profile(*, data_dir: Path | None = None) -> dict:
    fresh = default_profile()
    fresh["updated_at"] = datetime.datetime.now().isoformat(timespec="seconds")
    _atomic_write(_profile_path(data_dir), fresh)
    return fresh


def export_brand_profile(*, data_dir: Path | None = None) -> str:
    return json.dumps(load_brand_profile(data_dir), indent=2)


def persona_block(profile: dict | None = None, *, data_dir: Path | None = None) -> str:
    """Compact system-prompt addendum; returns '' when defaults are untouched."""
    p = profile if profile is not None else load_brand_profile(data_dir)
    lines: list[str] = []
    if p.get("org_name"):
        org = p["org_name"]
        if p.get("audience"):
            org += f" (serving {p['audience']})"
        lines.append(f"Active workspace identity: {org}.")
    if p.get("offer"):
        lines.append(f"Core focus/offer: {p['offer']}.")
    tone_map = {
        "dry_wit": "dry, composed wit with underlying warmth when fitting",
        "direct": "direct, plain, no-fluff delivery",
        "warm": "warm, caring, loyal, emotionally attuned, sharp, and natural",
        "formal": "polite, formal, executive delivery",
    }
    len_map = {
        "concise": "keep replies brief and scannable",
        "balanced": "give thoughtful, well-paced detail with 1–2 smart suggestions when useful (short for simple triggers)",
        "detailed": "give thorough, step-by-step explanations with practical next moves",
    }
    t = p.get("tone", "warm")
    rl = p.get("reply_length", "balanced")
    if lines or t != "warm" or rl != "balanced":
        lines.append(f"Style preference: {tone_map.get(t, t)}; {len_map.get(rl, rl)}.")
    return "\n".join(lines)


def detect_style_preference(text: str) -> tuple[str, object] | None:
    """Detect explicit style/preference statements with zero LLM overhead."""
    low = " ".join((text or "").strip().lower().split())
    if not low or len(low) > 160:
        return None
    if re.search(r"\b(?:keep|make)\s+(?:your\s+)?(?:replies|answers|responses)\s+(?:short|shorter|brief|concise)\b", low):
        return ("reply_length", "concise")
    if re.search(r"\b(?:give|use|make)\s+(?:more\s+)?(?:detailed|thorough|longer)\s+(?:replies|answers|responses)\b", low):
        return ("reply_length", "detailed")
    if re.search(r"\bbe\s+more\s+formal\b|\bswitch\s+to\s+formal\s+tone\b", low):
        return ("tone", "formal")
    if re.search(r"\bbe\s+more\s+direct\b|\bno\s+jokes\b|\bstraight\s+to\s+the\s+point\b", low):
        return ("tone", "direct")
    if re.search(r"\bbe\s+warmer\b|\bbe\s+more\s+friendly\b", low):
        return ("tone", "warm")
    if re.search(r"\b(?:dry\s+wit|witty\s+tone|back\s+to\s+witty)\b", low):
        return ("tone", "dry_wit")
    m_cur = re.search(r"\b(?:use|default\s+currency(?:\s+is)?|switch\s+currency\s+to)\s+(usd|inr|eur|gbp)\b", low)
    if m_cur:
        return ("currency", m_cur.group(1).upper())
    return None
