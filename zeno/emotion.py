"""Deterministic emotional cues + a small decaying mood state for Zeno.

Fast, local, and model-free: clear language cues pick an emotion and a
playful-dramatic response can be produced instantly without an LLM
round-trip. Nothing here stores message text -- only the mood, a repeat
counter for misnamed wake words, and timestamps.
"""
from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path

from .config import DATA_DIR

EMOTIONS = (
    "natural", "excited", "proud", "playful", "annoyed", "possessive",
    "hurt", "worried", "gentle", "grateful", "relieved", "apologetic",
    "sleepy",
)

# Legacy delivery labels still understood by the voice layer.
_DELIVERY_ALIASES = {
    "excited": "bright", "proud": "bright", "playful": "bright",
    "gentle": "gentle", "worried": "gentle", "hurt": "gentle",
    "apologetic": "gentle", "sleepy": "gentle",
    "annoyed": "natural", "possessive": "natural", "grateful": "natural",
    "relieved": "natural", "natural": "natural",
}

_LOCK = threading.Lock()
_STATE_PATH = DATA_DIR / "emotion_state.json"
# A mood is allowed to cool off instead of sticking forever.
_MISNAME_WINDOW_S = 600      # repeat misnames inside 10 min escalate
_MOOD_DECAY_S = 1800         # after 30 min idle the mood resets to natural


def default_state(now: float | None = None) -> dict:
    return {
        "mood": "natural",
        "intensity": 1,
        "misname_count": 0,
        "last_misname_at": 0.0,
        "last_wrong": "",
        "reaction_index": 0,
        "updated_at": float(now if now is not None else time.time()),
    }


def _coerce(state: dict | None, now: float) -> dict:
    merged = default_state(now)
    if isinstance(state, dict):
        merged.update({k: state[k] for k in merged if k in state})
    if merged["mood"] not in EMOTIONS:
        merged["mood"] = "natural"
    merged["intensity"] = max(1, min(3, int(merged.get("intensity") or 1)))
    merged["misname_count"] = max(0, int(merged.get("misname_count") or 0))
    merged["reaction_index"] = max(0, int(merged.get("reaction_index") or 0))
    return merged


def decay_state(state: dict | None, now: float | None = None) -> dict:
    """Return a decayed copy: stale moods cool down, stale misnames expire."""
    now = float(now if now is not None else time.time())
    out = _coerce(state, now)
    last_misname = float(out.get("last_misname_at") or 0.0)
    if last_misname and now - last_misname > _MISNAME_WINDOW_S:
        out["misname_count"] = 0
        out["last_wrong"] = ""
        if out["mood"] in ("annoyed", "possessive"):
            out["mood"] = "natural"
            out["intensity"] = 1
    if out.get("updated_at") and now - float(out["updated_at"]) > _MOOD_DECAY_S:
        out["mood"] = "natural"
        out["intensity"] = 1
        out["misname_count"] = 0
        out["last_wrong"] = ""
    return out


def load_state(path: Path | None = None, now: float | None = None) -> dict:
    now = float(now if now is not None else time.time())
    try:
        raw = json.loads((path or _STATE_PATH).read_text(encoding="utf-8"))
    except Exception:
        return default_state(now)
    return decay_state(raw if isinstance(raw, dict) else {}, now)


def save_state(state: dict, path: Path | None = None) -> None:
    try:
        target = path or _STATE_PATH
        target.parent.mkdir(parents=True, exist_ok=True)
        with _LOCK:
            target.write_text(json.dumps(_coerce(state, time.time())), encoding="utf-8")
    except Exception:
        pass  # Losing a mood is never worth breaking a reply.


def next_reaction_index(state: dict) -> int:
    """Rotate through a line pool without repeating the previous line."""
    index = int(state.get("reaction_index") or 0)
    state["reaction_index"] = index + 1
    return index


# ── misname detection ───────────────────────────────────────────────────────
# Near-miss spellings Whisper/ASR commonly produces for "Zeno" (mirrors the
# wake-word lists in ears.py), plus other assistants addressed vocatively.
_MISNAMES = (
    "xeno", "zeeno", "zino", "zenno", "zenoh", "zano", "zayno", "zeyno",
    "hesano", "hsano", "seno", "zena", "zenah", "zeenoh",
)
_OTHER_AI = (
    "alexa", "siri", "chatgpt", "chat gpt", "gpt", "claude", "gemini",
    "cortana", "bixby", "copilot",
)
_GREET = r"(?:hey|hi|hello|ok|okay|yo)\s+"
_NAME_ALT = "|".join(re.escape(n.rstrip(".")) for n in _MISNAMES)
_OTHER_ALT = "|".join(re.escape(n) for n in _OTHER_AI)
# Vocative at the start of the message, or right after a comma/semicolon:
# "hey xeno, ...", "xeno open ...", "okay xeno,...". Talking *about* a
# Xeno mid-sentence ("i read about xeno") does not match.
_MISNAME_RE = re.compile(
    rf"(?:^|[,;]\s*)(?:{_GREET})?({_NAME_ALT})\b\s*[,!.:]?\s*", re.I)
_OTHER_RE = re.compile(
    rf"(?:^|[,;]\s*)(?:{_GREET})?({_OTHER_ALT})\b\s*[,!.:]?\s*", re.I)
_CORRECT_RE = re.compile(rf"(?:^|[,;]\s*)(?:{_GREET})?zeno\b", re.I)


def misname_for(text: str) -> tuple[str, str] | None:
    """Return (wrong_token, kind) when the text *addresses* Zeno by a wrong
    name. kind is 'misname' or 'other-ai'. Correct 'Zeno' and the legacy
    name Aurelius/Aurellius never count as wrong."""
    raw = (text or "").strip()
    if not raw:
        return None
    m = _OTHER_RE.search(raw)
    if m:
        return m.group(1).lower(), "other-ai"
    m = _MISNAME_RE.search(raw)
    if m:
        return m.group(1).lower(), "misname"
    return None


def addresses_correctly(text: str) -> bool:
    return bool(_CORRECT_RE.search(text or ""))


def strip_vocative(text: str, wrong: str) -> str:
    """Remove a leading wrong-name vocative, keeping any real directive."""
    raw = (text or "").strip()
    pattern = re.compile(
        rf"^\s*(?:(?:hey|hi|hello|ok|okay|yo)\s+)?{re.escape(wrong)}\b[\s,:.!?]*",
        re.I)
    stripped = pattern.sub("", raw, count=1)
    return " ".join(stripped.split()) if stripped != raw else raw


def record_misname(state: dict, wrong: str, kind: str = "misname",
                   now: float | None = None) -> dict:
    """Escalate on repeats inside the window; a fresh window restarts."""
    now = float(now if now is not None else time.time())
    out = decay_state(state, now)
    last = float(out.get("last_misname_at") or 0.0)
    out["misname_count"] = (int(out["misname_count"]) + 1) if (
        last and now - last <= _MISNAME_WINDOW_S) else 1
    out["last_misname_at"] = now
    out["last_wrong"] = wrong
    out["updated_at"] = now
    # Another assistant is ruder than a slip: starts one rung hotter, and
    # everything from the second offence on is openly possessive.
    rung = out["misname_count"] + (1 if kind == "other-ai" else 0)
    out["mood"] = "possessive" if rung >= 2 else "annoyed"
    out["intensity"] = max(1, min(3, rung))
    return out


def record_positive(state: dict, kind: str, now: float | None = None) -> dict:
    """Apology forgives outright; a correct name or thanks softens a rung."""
    now = float(now if now is not None else time.time())
    out = decay_state(state, now)
    out["updated_at"] = now
    if kind == "apology":
        out["misname_count"] = 0
        out["last_wrong"] = ""
        out["mood"] = "relieved"
        out["intensity"] = 1
    elif kind in ("correct-name", "thanks"):
        out["misname_count"] = max(0, int(out["misname_count"]) - 1)
        if out["misname_count"] == 0 and out["mood"] in ("annoyed", "possessive"):
            out["mood"] = "relieved" if kind == "correct-name" else "grateful"
            out["intensity"] = 1
    return out


# ── emotion classification ──────────────────────────────────────────────────
_SAD_RE = re.compile(
    r"\b(?:i(?:'m| am| feel) (?:overwhelmed|scared|anxious|heartbroken|sad|depressed|lonely|crying)|"
    r"i just lost my|my .{1,24} passed away|feeling (?:awful|terrible|down)|"
    r"i(?:'m| am) (?:not okay|not ok))\b", re.I)
_GOOD_NEWS_RE = re.compile(
    r"\b(?:i got the job|we did it|i passed|i got accepted|i finally finished|"
    r"i won|i got promoted|she said yes|he said yes|we(?:'re| are) engaged)\b", re.I)
_PROUD_RE = re.compile(r"\b(?:i(?:'m| am) so proud|i did it|i made it|nailed it)\b", re.I)
_TIRED_RE = re.compile(r"\b(?:i(?:'m| am) (?:tired|sleepy|exhausted|worn out)|so (?:tired|sleepy)|yawning)\b", re.I)
_BORED_RE = re.compile(r"\b(?:i(?:'m| am) bored|so bored)\b", re.I)
_WORRIED_RE = re.compile(r"\b(?:i(?:'m| am) worried|i(?:'m| am) concerned|worried about|scared of)\b", re.I)
_JOKE_RE = re.compile(r"\b(?:just kidding|joking|lol|haha|teasing you)\b", re.I)
_HURT_RE = re.compile(r"\b(?:you (?:ignored|hate|never listen)|nobody (?:loves|cares)|shut up|go away)\b", re.I)
_THANKS_RE = re.compile(r"\b(?:thank you|thanks|thx)\b", re.I)
_APOLOGY_RE = re.compile(r"\b(?:sorry|forgive me|my bad|i apologise|i apologize)\b", re.I)


def emotion_for(message: str = "", reply: str = "", state: dict | None = None,
                now: float | None = None) -> str:
    """Pick the emotional delivery from clear cues (no model, no mic)."""
    text = (message or "").strip().lower()
    opening = (reply or "").strip().lower()[:160]
    current = decay_state(state, now) if state else None
    wrong = misname_for(message or "")
    if wrong:
        if wrong[1] == "other-ai" or (current and current.get("mood") == "possessive"):
            return "possessive"
        return "annoyed"
    if _HURT_RE.search(text):
        return "hurt"
    if _SAD_RE.search(text):
        return "gentle"
    if _TIRED_RE.search(text):
        return "sleepy"
    if _BORED_RE.search(text):
        return "playful"
    if _APOLOGY_RE.search(text):
        return "relieved"
    if _THANKS_RE.search(text):
        return "grateful"
    if _JOKE_RE.search(text):
        return "playful"
    if _PROUD_RE.search(text):
        return "proud"
    if _GOOD_NEWS_RE.search(text):
        return "excited"
    if _WORRIED_RE.search(text):
        return "worried"
    if opening.startswith(("i’m sorry to hear", "i'm sorry to hear", "that sounds hard", "i'm sorry,")):
        return "gentle"
    if opening.startswith(("congratulations", "well done", "you did it")):
        return "proud"
    if opening.startswith(("i'm so proud", "i’m so proud")):
        return "proud"
    # Only lingering moods colour the next plain turn; bright ones were
    # for that reply only and must not bleed into unrelated commands.
    if current and current.get("mood") in ("annoyed", "possessive", "hurt", "worried"):
        return str(current["mood"])
    return "natural"


def delivery_alias(emotion: str) -> str:
    return _DELIVERY_ALIASES.get(emotion or "natural", "natural")


def auto_mood(now: float | None = None, *, weather: str = "") -> str:
    """Subtle time-aware baseline mood nudge when no stronger cue applies."""
    import datetime

    dt = datetime.datetime.fromtimestamp(float(now if now is not None else time.time()))
    hour = dt.hour
    if hour >= 23 or hour < 5:
        return "sleepy"
    if any(condition in weather.lower() for condition in ("rain", "snow", "thunderstorm")):
        return "gentle"
    if 5 <= hour < 10:
        return "natural"
    if dt.weekday() >= 5 and 10 <= hour < 20:
        return "playful"
    return "natural"
