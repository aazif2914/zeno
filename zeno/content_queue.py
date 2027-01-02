"""Honest local content queue (approval-first, never fakes publishing).

Stores social, ad, and notice drafts per profile inside ``content_queue.json``
with explicit status (``pending_approval`` / ``approved_ready`` / ``archived``).
"""
from __future__ import annotations

import datetime
import json
import threading
from functools import wraps
from pathlib import Path
from tempfile import NamedTemporaryFile

from . import config as _cfg

_QUEUE_FILE = "content_queue.json"
_MAX_ITEMS = 100
queue_lock = threading.RLock()


def _serialized(fn):
    @wraps(fn)
    def locked(*args, **kwargs):
        with queue_lock:
            return fn(*args, **kwargs)
    return locked


def _queue_path(data_dir: Path | None = None) -> Path:
    if data_dir is not None:
        return Path(data_dir) / _QUEUE_FILE
    try:
        from .profiles import profile_data_dir

        return profile_data_dir() / _QUEUE_FILE
    except Exception:
        return _cfg.DATA_DIR / _QUEUE_FILE


def load_queue(*, data_dir: Path | None = None) -> list[dict]:
    path = _queue_path(data_dir)
    if not path.is_file():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return list(raw) if isinstance(raw, list) else []
    except Exception:
        return []


def _save_queue(items: list[dict], *, data_dir: Path | None = None) -> None:
    path = _queue_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as tmp:
        pending = Path(tmp.name)
        try:
            json.dump(items[-_MAX_ITEMS:], tmp, indent=2)
        except Exception:
            tmp.close()
            pending.unlink(missing_ok=True)
            raise
    try:
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)


@_serialized
def enqueue_post(channel: str, content: str, *, data_dir: Path | None = None) -> dict:
    """Queue a content/ad draft for review (never claims it was published)."""
    ch = (channel or "general").strip().lower()[:40]
    body = (content or "").strip()[:2000]
    if not body:
        raise ValueError("Draft content is required.")
    items = load_queue(data_dir=data_dir)
    next_id = max((int(i.get("id") or 0) for i in items), default=0) + 1
    entry = {
        "id": next_id,
        "channel": ch,
        "content": body,
        "status": "pending_approval",
        "created_at": datetime.datetime.now().isoformat(timespec="seconds"),
    }
    items.append(entry)
    _save_queue(items, data_dir=data_dir)
    return {
        "ok": True,
        "item": entry,
        "text": (
            f"Queued draft #{next_id} for {ch} (status: pending_approval).\n"
            "Not published automatically — review and post or approve when ready."
        ),
    }


def queue_summary(*, data_dir: Path | None = None, limit: int = 10) -> dict:
    items = load_queue(data_dir=data_dir)
    if not items:
        return {"ok": True, "count": 0, "items": [], "text": "Content queue is empty."}
    shown = items[-max(1, int(limit)):][::-1]
    lines = [f"Content queue ({len(items)} item(s)):"]
    for i in shown:
        snippet = str(i.get("content") or "").replace("\n", " ")[:70]
        lines.append(f"- #{i.get('id')} [{i.get('channel')}] ({i.get('status')}): {snippet}")
    return {"ok": True, "count": len(items), "items": shown, "text": "\n".join(lines)}
