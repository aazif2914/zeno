"""Lightweight on-demand alert check (zero background polling bloat).

Surfaces only actionable items that genuinely need attention:
  - pending approvals waiting for human yes
  - overdue / due-today CRM follow-ups
  - paused specialist agents
  - failing flow runs from today
"""
from __future__ import annotations

import datetime
from pathlib import Path

from . import config as _cfg


def check_alerts(
    *,
    data_dir: Path | None = None,
    memory=None,
    suite=None,
    today: str | None = None,
    now: datetime.datetime | None = None,
    problems_snapshot: dict | None = None,
) -> dict:
    """Return actionable alerts without modifying or sending anything."""
    root = Path(data_dir) if data_dir is not None else _cfg.DATA_DIR
    local_now = (now.astimezone() if now.tzinfo else now.replace(tzinfo=datetime.datetime.now().astimezone().tzinfo)) if now is not None else datetime.datetime.now().astimezone()
    today_s = today or local_now.date().isoformat()
    alerts: list[str] = []
    unavailable: list[str] = []
    problems: dict | None = None

    if memory is not None and hasattr(memory, "pending_actions"):
        try:
            pending = memory.pending_actions()
            if pending:
                alerts.append(f"{len(pending)} action(s) waiting in Approvals — review before executing.")
        except Exception:
            unavailable.append("approvals")

    if suite is not None and hasattr(suite, "deal_due"):
        try:
            due = suite.deal_due(today_s)
            overdue = [d for d in due if str(d.get("due_date") or "") < today_s]
            due_now = [d for d in due if str(d.get("due_date") or "") == today_s]
            if overdue:
                alerts.append(f"{len(overdue)} overdue CRM follow-up(s) — run `followup`.")
            if due_now:
                alerts.append(f"{len(due_now)} CRM follow-up(s) due today.")
        except Exception:
            unavailable.append("crm")

    try:
        from .flows import _load_store

        fails = [
            r for r in (_load_store(root).get("runs") or [])
            if str(r.get("at") or "").startswith(today_s) and not r.get("ok")
        ]
        if fails:
            alerts.append(f"{len(fails)} flow run(s) failed today — run `flows` to inspect.")
    except Exception:
        unavailable.append("flows")

    try:
        from .agents import load_agents_state

        paused = load_agents_state(data_dir=root).get("disabled") or []
        if paused:
            alerts.append(f"Paused specialist(s): {', '.join(paused)}.")
    except Exception:
        unavailable.append("agents")

    if problems_snapshot is not None:
        try:
            from .problem_watch import evaluate_problems

            if now is not None:
                ref_now = local_now
            elif today is None or today_s == local_now.date().isoformat():
                ref_now = local_now
            else:
                ref_now = datetime.datetime.combine(
                    datetime.date.fromisoformat(today_s), datetime.time.min, tzinfo=local_now.tzinfo
                )
            problems = evaluate_problems(problems_snapshot, now=ref_now)
            for item in problems["items"]:
                alerts.append(f"[{item['kind']}] {item['why']} Next: {item['next_step']}")
            for missing in problems["unavailable"]:
                if missing not in unavailable:
                    unavailable.append(missing)
        except Exception:
            if "problems" not in unavailable:
                unavailable.append("problems")

    status = "partial" if unavailable else "done"
    if alerts:
        text = f"Actionable Alerts ({len(alerts)}):\n" + "\n".join(f"! {a}" for a in alerts)
        if unavailable:
            text += f"\nUnavailable (not checked): {', '.join(unavailable)}."
    elif unavailable:
        text = (
            f"Partial check — could not verify: {', '.join(unavailable)}. "
            "Do not treat this as all clear."
        )
    else:
        text = "All clear — no pending approvals, overdue follow-ups, or failed flows."
    payload = {
        "ok": True,
        "status": status,
        "count": len(alerts),
        "alerts": alerts,
        "unavailable": unavailable,
        "text": text,
    }
    if problems is not None:
        payload["problems"] = problems
    return payload
