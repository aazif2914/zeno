"""Curated owner context, local daily timeline, and opt-in weather snapshot."""
from __future__ import annotations

from datetime import date, datetime, timedelta
import json
import math
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
import time

from .private_text import mask_secrets
from .conversation import private_input

OWNER_FIELDS = ("name", "role", "tone", "goals")
_WEATHER_AGE = 6 * 3600


def _owner_path(memory) -> Path | None:
    from . import config

    if str(memory.db_path) == ":memory:":
        return None
    directory = memory.db_path.parent
    return (config.CONFIG_DIR if directory == config.DATA_DIR else directory) / "owner.md"


def owner(memory) -> dict[str, str]:
    path = _owner_path(memory)
    values = {}
    try:
        if path is not None and path.stat().st_size <= 8192:
            for line in path.read_text(encoding="utf-8-sig").splitlines():
                key, _, value = line.partition(":")
                key, value = key.strip().lower(), value.strip()
                if key in OWNER_FIELDS and value:
                    clean = mask_secrets(value)
                    if key != "name" or clean == value:
                        values[key] = clean[:400]
    except (OSError, UnicodeError):
        pass
    legacy_name = values.pop("name", "")
    if name := memory.resolve_companion_name(legacy_name):
        if mask_secrets(name) == name:
            values["name"] = name
    return values


def save_owner(memory, body: dict) -> dict:
    path = _owner_path(memory)
    if path is None:
        raise ValueError("An active local profile is required.")
    values = owner(memory)
    original_name = body.get("original_name")
    updated_name = None
    for key in OWNER_FIELDS:
        if key not in body:
            continue
        raw = body[key]
        if not isinstance(raw, str) or len(raw) > (60 if key == "name" else 400):
            raise ValueError("Shorten the owner profile fields.")
        value = " ".join(raw.split())
        if private_input(value) or value != mask_secrets(value):
            raise ValueError("Keep credentials out of your owner profile.")
        if key == "name":
            if original_name is not None and value == original_name:
                continue
            updated_name = value
        values[key] = value
    lines = ["# Owner profile", "", *(f"{key.title()}: {values.get(key, '')}" for key in OWNER_FIELDS if key != "name")]
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as tmp:
        tmp.write("\n".join(lines) + "\n")
        staged = Path(tmp.name)
    try:
        staged.replace(path)
    finally:
        if staged.exists():
            staged.unlink()
    if updated_name:
        memory.save_companion_detail("name", updated_name, origin="Owner profile")
    elif updated_name == "":
        memory.clear_companion_name()
    return owner(memory)


def timeline(memory, day: str = "") -> dict:
    try:
        selected = date.fromisoformat(day) if day else date.today()
        start = datetime.combine(selected, datetime.min.time()).timestamp()
        end = datetime.combine(selected + timedelta(days=1), datetime.min.time()).timestamp()
    except (ValueError, OverflowError, OSError) as error:
        raise ValueError("Choose a valid local date.") from error
    counts = memory.conn.execute(
        """SELECT COUNT(*), COUNT(DISTINCT thread_id) FROM conversation
           WHERE created_at>=? AND created_at<? AND NOT private_input(text)""", (start, end),
    ).fetchone()
    rows = memory.conn.execute(
        """SELECT id, thread_id, text, status, created_at FROM conversation
           WHERE created_at>=? AND created_at<? AND NOT private_input(text)
           ORDER BY created_at DESC, id DESC LIMIT 24""", (start, end),
    ).fetchall()
    return {"day": selected.isoformat(), "count": counts[0], "threads": counts[1],
            "items": [{"id": row["id"], "thread": row["thread_id"], "status": row["status"],
                       "at": row["created_at"], "text": " ".join(mask_secrets(row["text"]).split())[:160]}
                      for row in rows]}


def weather(memory) -> dict:
    entries = memory.workspace_items("ambient_weather")
    if not entries:
        return {}
    try:
        row = entries[0]
        snapshot = json.loads(row["value"])
        return {"city": row["name"], "summary": snapshot["summary"], "checked_at": row["saved_at"],
                "fresh": max(0, time.time() - row["saved_at"]) <= _WEATHER_AGE}
    except (ValueError, KeyError, TypeError):
        return {}


def refresh_weather(memory, city: str) -> dict:
    from .workstation import weather as get_weather

    if not isinstance(city, str) or not re.fullmatch(r"[\w .,'’-]{2,80}", city.strip()):
        raise ValueError("Enter a city name.")
    city = city.strip()
    cached = weather(memory)
    if cached.get("city", "").casefold() == city.casefold() and time.time() - cached["checked_at"] < 120:
        return cached
    data = get_weather(city)
    temp = data.get("temp_c")
    if not data.get("ok") or not isinstance(temp, (float, int)) or not math.isfinite(temp):
        raise ValueError("Weather is unavailable for this city.")
    condition = str(data.get("condition") or "conditions unavailable")
    place = str(data.get("place") or city)
    summary = f"{temp:g} °C and {condition} in {place}"[:110]
    entries = memory.workspace_items("ambient_weather")
    memory.save_workspace_item("ambient_weather", city, json.dumps({"summary": summary}),
                               entries[0]["id"] if entries else "")
    return weather(memory)


def clear_weather(memory) -> None:
    for item in memory.workspace_items("ambient_weather"):
        memory.remove_workspace_item("ambient_weather", item["id"])

