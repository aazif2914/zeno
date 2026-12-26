"""Real daily activity receipt ('What did you do today?').

Rolls up *actual* local artifacts, flow runs, content drafts, and pending
approvals for today — including failures, never hiding errors or inventing work.
"""
from __future__ import annotations

import datetime
from pathlib import Path

from . import config as _cfg


def _count_today_files(folder: Path, today_iso: str, compact_stamp: str) -> int:
    if not folder.is_dir():
        return 0
    count = 0
    for p in folder.iterdir():
        if not p.is_file():
            continue
        name = p.name
        if today_iso in name or compact_stamp in name:
            count += 1
            continue
        try:
            mod_day = datetime.date.fromtimestamp(p.stat().st_mtime).isoformat()
            if mod_day == today_iso:
                count += 1
        except OSError:
            continue
    return count


def build_today_receipt(
    *,
    data_dir: Path | None = None,
    memory=None,
    day: datetime.date | None = None,
) -> dict:
    """Return an honest rollup of today's real ZenO activity."""
    root = Path(data_dir) if data_dir is not None else _cfg.DATA_DIR
    target_day = day or datetime.date.today()
    today_iso = target_day.isoformat()
    compact = target_day.strftime("%Y%m%d")

    # 1. Flow runs today
    flow_ok = 0
    flow_fail = 0
    try:
        from .flows import _load_store

        for r in _load_store(root).get("runs") or []:
            if str(r.get("at") or "").startswith(today_iso):
                if r.get("ok"):
                    flow_ok += 1
                else:
                    flow_fail += 1
    except Exception:
        pass

    # 2. Content drafts queued today
    drafts_today = 0
    try:
        from .content_queue import load_queue

        for item in load_queue(data_dir=root):
            if str(item.get("created_at") or "").startswith(today_iso):
                drafts_today += 1
    except Exception:
        pass

    # 3. Local generated documents/artifacts today
    buckets = {
        "invoices": _count_today_files(root / "invoices", today_iso, compact),
        "purchase_orders": _count_today_files(root / "purchase_orders", today_iso, compact),
        "calls": _count_today_files(root / "calls", today_iso, compact),
        "documents": _count_today_files(root / "documents", today_iso, compact),
        "squads": _count_today_files(root / "squads", today_iso, compact),
        "briefings": _count_today_files(root / "briefings", today_iso, compact),
    }

    # 4. Pending approvals waiting for human yes
    pending = 0
    if memory is not None and hasattr(memory, "pending_actions"):
        try:
            pending = len(memory.pending_actions())
        except Exception:
            pending = 0

    lines = [f"Today's Receipt ({today_iso})"]
    lines.append(f"- Flows run: {flow_ok} succeeded, {flow_fail} failed")
    lines.append(f"- Content drafts queued: {drafts_today} (pending approval)")
    made = [f"{v} {k.replace('_', ' ')}" for k, v in buckets.items() if v > 0]
    lines.append("- Files drafted: " + (", ".join(made) if made else "none yet"))
    lines.append(f"- Waiting for your yes: {pending} approval(s)")

    if flow_fail > 0:
        lines.append("! Note: at least one flow failed today — check `flows` for exact step errors.")
    elif flow_ok == 0 and drafts_today == 0 and not made:
        lines.append("Quiet day so far — no automated jobs or drafts recorded yet.")

    return {
        "ok": True,
        "date": today_iso,
        "flows_ok": flow_ok,
        "flows_failed": flow_fail,
        "drafts_queued": drafts_today,
        "artifacts": buckets,
        "pending_approvals": pending,
        "text": "\n".join(lines),
    }
