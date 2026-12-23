"""Portable encrypted workspace snapshots stored in a user-selected sync folder."""
from __future__ import annotations
import base64
import hashlib
import json
import os
import re
from pathlib import Path
from tempfile import NamedTemporaryFile

from .studio import APP_TARGETS, label, parse_sequence

MAX_ENVELOPE = 1_500_000
_FILENAME = re.compile(r"zeno-[0-9a-f]{24}\.json")
_SYNC_PROFILE_TOPICS = {"name", "answer length", "preferred editor"}


def _folder(path: str) -> Path:
    if not isinstance(path, str) or not path.strip():
        raise ValueError("Select an existing cloud folder.")
    root = Path(path).expanduser()
    if not root.is_absolute() or not root.is_dir():
        raise ValueError("Enter the absolute path to an existing cloud folder.")
    return root.resolve()


def valid_envelope(value) -> dict:
    if not isinstance(value, dict) or set(value) != {"version", "salt", "iv", "ciphertext"} or value["version"] != 1:
        raise ValueError("Invalid encrypted snapshot.")
    digits = {}
    try:
        for key, bounds in {"salt": (16, 16), "iv": (12, 12), "ciphertext": (17, MAX_ENVELOPE * 3 // 4)}.items():
            text = value[key]
            if not isinstance(text, str) or len(text) > MAX_ENVELOPE:
                raise ValueError
            decoded = base64.b64decode(text, validate=True)
            if not bounds[0] <= len(decoded) <= bounds[1]:
                raise ValueError
            digits[key] = text
    except (ValueError, TypeError):
        raise ValueError("Invalid encrypted snapshot.") from None
    return {"version": 1, **digits}


def snapshot(memory, include_profile: bool) -> dict:
    kinds = ("sequence", "alias")
    return {"format": "zeno-sync-v1", "items": [
        {"kind": item["kind"], "name": item["name"], "value": item["value"]}
        for kind in kinds for item in memory.workspace_items(kind)
    ], "profile": [{"topic": fact["topic"], "text": fact["text"]} for fact in memory.companion_details()
                   if fact["topic"] in _SYNC_PROFILE_TOPICS]
        if include_profile else []}


def merge(memory, snapshot_body) -> dict:
    if not isinstance(snapshot_body, dict) or snapshot_body.get("format") != "zeno-sync-v1":
        raise ValueError("This snapshot is incompatible.")
    items, profile = snapshot_body.get("items"), snapshot_body.get("profile")
    if not isinstance(items, list) or not isinstance(profile, list) or len(items) > 200 or len(profile) > 6:
        raise ValueError("This snapshot exceeds the workspace limits.")
    clean, clean_profile = [], []
    for item in items:
        if not isinstance(item, dict) or item.get("kind") not in ("sequence", "alias"):
            raise ValueError("Unexpected item in the snapshot.")
        kind, title, value = item["kind"], label(item.get("name")), item.get("value")
        if kind == "sequence":
            value = "\n".join(parse_sequence(value))
        elif value not in APP_TARGETS:
            raise ValueError("Unexpected app shortcut in the snapshot.")
        clean.append((kind, title, value))
    for fact in profile:
        if not isinstance(fact, dict) or fact.get("topic") not in _SYNC_PROFILE_TOPICS:
            raise ValueError("Unexpected profile item in the snapshot.")
        topic = fact["topic"]
        prefix = f"My {topic} is "
        text = fact.get("text")
        if not isinstance(text, str) or not text.startswith(prefix) or not text.endswith("."):
            raise ValueError("Unexpected profile item in the snapshot.")
        clean_profile.append((topic, label(text[len(prefix):-1])))
    return memory.merge_sync_items(clean, clean_profile)


def operate(memory, action, body):
    if action == "export":
        return snapshot(memory, body.get("profile") is True)
    if action == "merge":
        return merge(memory, body.get("snapshot"))
    root = _folder(body.get("folder"))
    if action == "list":
        entries = []
        for path in root.iterdir():
            if _FILENAME.fullmatch(path.name) and not path.is_symlink() and path.is_file():
                stat = path.stat()
                if stat.st_size <= MAX_ENVELOPE:
                    entries.append({"name": path.name, "modified": stat.st_mtime})
        return {"files": sorted(entries, key=lambda row: -row["modified"])[:30]}
    if action == "read":
        name = body.get("name")
        if not isinstance(name, str) or not _FILENAME.fullmatch(name):
            raise ValueError("Choose a valid Zeno snapshot.")
        path = root / name
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_ENVELOPE:
            raise ValueError("That snapshot is unavailable.")
        with path.open("rb") as file:
            raw = file.read(MAX_ENVELOPE + 1)
        if len(raw) > MAX_ENVELOPE:
            raise ValueError("That snapshot is too large.")
        return valid_envelope(json.loads(raw))
    if action == "write":
        payload = json.dumps(valid_envelope(body.get("envelope")), separators=(",", ":")).encode()
        if len(payload) > MAX_ENVELOPE:
            raise ValueError("That snapshot is too large.")
        name = "zeno-" + hashlib.sha256(payload).hexdigest()[:24] + ".json"
        destination = root / name
        with NamedTemporaryFile(dir=root, suffix=".pending", delete=False) as temp:
            temp.write(payload)
            temp_path = Path(temp.name)
        try:
            if not destination.exists():
                os.replace(temp_path, destination)
        finally:
            temp_path.unlink(missing_ok=True)
        return {"name": name}
    raise ValueError("Unknown sync operation.")
