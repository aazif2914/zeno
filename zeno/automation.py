"""Automation upgrades: natural-language schedules, trigger rules,
memory consolidation, morning routine.

Daily schedules follow local time. Interval jobs run after their elapsed interval.
Rules are simple when/then pairs checked on each tick (file changes,
reminder dues, competitor price drops stored as facts).
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

from .config import DATA_DIR, load_settings

RULES_FILE = DATA_DIR / "rules.json"
MORNING_STAMP = DATA_DIR / "morning_last.txt"
CONSOLIDATE_STAMP = DATA_DIR / "consolidated_last.txt"
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")

def parse_schedule(text: str) -> dict | None:
    """Parse an interval or a local daily time without changing the command."""
    text = text.strip()
    interval = re.fullmatch(r"every\s+(\d+)\s*(minutes?|hours?|mins?|hrs?)\s+(.+)", text, re.I)
    if interval:
        count, unit, command = interval.groups()
        seconds = int(count) * (60 if unit.lower().startswith("min") else 3600)
        if 0 < seconds <= 31_536_000:
            return {"every_seconds": seconds, "local_time": "", "command": command,
                    "label": f"every {count} {unit}: {command}"}
        return None

    days = "|".join(WEEKDAYS)
    daily = re.fullmatch(rf"(?:every\s+(morning|evening|day|weekday|{days})|daily)\s+(.+)", text, re.I)
    if not daily:
        return None
    cadence = (daily[1] or "day").lower()
    command = daily[2]
    when = re.fullmatch(
        r"(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\s+(.+)", command, re.I)
    hour, minute = (20 if cadence == "evening" else 8), 0
    if when:
        hours, minutes, suffix, command = when.groups()
        hour, minute = int(hours), int(minutes or 0)
        if suffix:
            if not 1 <= hour <= 12:
                return None
            hour = hour % 12 + (12 if suffix.lower() == "pm" else 0)
        if hour > 23 or minute > 59:
            return None
    elif command.lower().startswith("at ") or cadence in WEEKDAYS:
        return None
    local_time = f"{hour:02d}:{minute:02d}"
    days_mask = (1 << WEEKDAYS.index(cadence)) if cadence in WEEKDAYS else (31 if cadence == "weekday" else 127)
    label = f"every {cadence}" if days_mask != 127 else "daily"
    return {"every_seconds": 86400, "local_time": local_time, "command": command,
            "days_mask": days_mask, "label": f"{label} at {local_time} local time: {command}"}


def add_schedule(memory, text: str) -> dict:
    parsed = parse_schedule(text)
    if not parsed:
        return {"ok": False, "detail": "Try 'every morning at 8am briefing' or 'every 2 hours run watchers'."}
    from .conversation import private_input

    if private_input(parsed["command"]):
        return {"ok": False, "detail": "Credential commands cannot be scheduled."}
    job_id = memory.add_job(parsed["command"], parsed["every_seconds"], parsed["local_time"],
                            days_mask=parsed.get("days_mask", 127))
    return {"ok": True, "job_id": job_id, **parsed}


def list_schedules(memory) -> list[dict]:
    return memory.list_jobs()


# ── rules ──────────────────────────────────────────────────────────────────

def _rules_path(data_dir: Path | None = None) -> Path:
    return Path(data_dir) / "rules.json" if data_dir is not None else RULES_FILE


def load_rules(*, data_dir: Path | None = None) -> list[dict]:
    path = _rules_path(data_dir)
    try:
        return json.loads(path.read_text(encoding="utf-8")) \
            if path.exists() else []
    except Exception:
        return []


def save_rules(rules: list[dict], *, data_dir: Path | None = None) -> None:
    import uuid

    path = _rules_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".{uuid.uuid4().hex}.tmp")
    try:
        tmp.write_text(json.dumps(rules, indent=2), encoding="utf-8")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def add_rule(when: str, command: str, *, data_dir: Path | None = None) -> dict:
    rules = load_rules(data_dir=data_dir)
    rule = {"when": when.strip(), "command": command.strip(), "created_at": time.time()}
    rules.append(rule)
    save_rules(rules, data_dir=data_dir)
    return rule


_WHEN_FILE_RE = re.compile(r"file changes in (.+)$", re.I)
_WHEN_PRICE_RE = re.compile(r"price below ([\d.]+) for (.+)$", re.I)


def check_rules(memory, brain=None, *, data_dir: Path | None = None) -> list[dict]:
    """Evaluate rules; execute command via brain when given. Returns fired."""
    fired = []
    rules = load_rules(data_dir=data_dir)
    changed = False
    for rule in rules:
        when = rule.get("when", "")
        hit = False
        mf = _WHEN_FILE_RE.search(when)
        if mf:
            from .perception import scan_folder
            r = scan_folder(mf.group(1).strip())
            hit = bool(r.get("ok") and (r["new"] or r["changed"]))
        else:
            mp = _WHEN_PRICE_RE.search(when)
            if mp:
                hit = _price_below(memory, mp.group(2).strip(), float(mp.group(1)))
        if hit and not rule.get("last_hit") and brain is not None:
            result = ""
            try:
                from .actions import run_background_action

                result = run_background_action(brain, rule.get("command", ""))[:200]
            except Exception:
                result = "Rule command failed."
            memory.audit("rules", "fired", f"{when} -> {rule.get('command')}")
            fired.append({"when": when, "command": rule.get("command", ""),
                          "result": result})
        if brain is not None and bool(rule.get("last_hit")) != hit:
            rule["last_hit"] = hit
            changed = True
    if changed:
        save_rules(rules, data_dir=data_dir)
    return fired


def _price_below(memory, needle: str, threshold: float) -> bool:
    import re as _re
    best = None
    for f in memory.recall(needle, limit=20):
        nums = [float(x.replace(",", "")) for x in
                _re.findall(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+\.\d+", f["text"])]
        for n in nums:
            if best is None or n < best:
                best = n
    return best is not None and best < threshold


# ── memory consolidation (nightly extractive summaries) ────────────────────

def consolidate_memory(memory, min_facts: int = 6, *, data_dir: Path | None = None) -> dict:
    """Summarize raw facts per topic into clean summary facts (source tag
    'consolidation'), so recall returns signal instead of transcript noise."""
    rows = memory.recall("", limit=500)
    by_topic: dict[str, list[str]] = {}
    for f in rows:
        if f.get("source") == "consolidation":
            continue
        by_topic.setdefault(f.get("topic") or "general", []).append(f["text"])
    made = 0
    for topic, texts in by_topic.items():
        if len(texts) < min_facts:
            continue
        # Extractive: longest factual sentences, deduped, capped.
        ranked = sorted(set(texts), key=lambda s: -len(s))[:4]
        summary = f"Summary[{topic}]: " + " ".join(ranked)
        if memory.remember(summary, source="consolidation", topic=f"summary:{topic}"):
            made += 1
    stamp = Path(data_dir) / "consolidated_last.txt" if data_dir is not None else CONSOLIDATE_STAMP
    stamp.parent.mkdir(parents=True, exist_ok=True)
    stamp.write_text(str(time.time()), encoding="utf-8")
    memory.audit("consolidation", "run", f"summaries={made}")
    return {"ok": True, "summaries": made, "topics": len(by_topic)}


def consolidation_due(interval_s: float = 86400, *, data_dir: Path | None = None) -> bool:
    stamp = Path(data_dir) / "consolidated_last.txt" if data_dir is not None else CONSOLIDATE_STAMP
    try:
        last = float(stamp.read_text(encoding="utf-8"))
        return time.time() - last >= interval_s
    except Exception:
        return True


# ── morning routine ────────────────────────────────────────────────────────

def morning_settings() -> dict:
    cfg = load_settings()
    return {"enabled": bool(cfg.get("morning_routine")),
            "time": str(cfg.get("morning_time") or "08:00")}


def morning_due(now: float | None = None, *, data_dir: Path | None = None) -> bool:
    st = morning_settings()
    if not st["enabled"]:
        return False
    now = time.time() if now is None else now
    lt = time.localtime(now)
    try:
        hh, mm = (int(x) for x in st["time"].split(":"))
    except Exception:
        hh, mm = 8, 0
    if (lt.tm_hour, lt.tm_min) < (hh, mm):
        return False
    stamp = Path(data_dir) / "morning_last.txt" if data_dir is not None else MORNING_STAMP
    try:
        last = float(stamp.read_text(encoding="utf-8"))
        if time.localtime(last)[:3] == lt[:3]:
            return False
    except Exception:
        pass
    return True


def mark_morning_done(*, data_dir: Path | None = None) -> None:
    stamp = Path(data_dir) / "morning_last.txt" if data_dir is not None else MORNING_STAMP
    stamp.parent.mkdir(parents=True, exist_ok=True)
    stamp.write_text(str(time.time()), encoding="utf-8")


def run_morning_routine(memory, speak: bool = False, brain=None, *, data_dir: Path | None = None) -> dict:
    from .brief import build_briefing

    text = build_briefing(memory)
    mark_morning_done(data_dir=data_dir)
    out = {"ok": True, "briefing": text[:500]}
    cfg = load_settings()
    if speak or cfg.get("morning_voice"):
        try:
            from .voice import speak as voice_speak
            first = ". ".join(text.split(". ")[:3])
            out["spoken"] = bool(voice_speak(first).get("ok"))
        except Exception:
            out["spoken"] = False
    blk = cfg.get("telegram") or {}
    if cfg.get("morning_telegram") is True and blk.get("bot_token") and blk.get("chat_id"):
        _, approval_id = memory.request_action("send_message", "Send the morning briefing to Telegram",
                                               json.dumps({"channel": "telegram", "text": text[:1500]}))
        outcome = brain._exec_if_auto("send", approval_id) if brain is not None else None
        out["telegram"] = outcome.status if outcome is not None else "waiting_approval"
    memory.audit("routine", "morning", f"spoken={out.get('spoken')} telegram={out.get('telegram')}")
    return out
