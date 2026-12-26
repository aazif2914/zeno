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
) -> dict:
    """Return actionable alerts without modifying or sending anything."""
    root = Path(data_dir) if data_dir is not None else _cfg.DATA_DIR
    today_s = today or datetime.date.today().isoformat()
    alerts: list[str] = []

    if memory is not None and hasattr(memory, "pending_actions"):
        try:
            pending = memory.pending_actions()
            if pending:
                alerts.append(f"{len(pending)} action(s) waiting in Approvals — review before executing.")
        except Exception:
            pass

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
            pass

    try:
        from .flows import _load_store

        fails = [
            r for r in (_load_store(root).get("runs") or [])
            if str(r.get("at") or "").startswith(today_s) and not r.get("ok")
        ]
        if fails:
            alerts.append(f"{len(fails)} flow run(s) failed today — run `flows` to inspect.")
    except Exception:
        pass

    try:
        from .agents import load_agents_state

        paused = load_agents_state(data_dir=root).get("disabled") or []
        if paused:
            alerts.append(f"Paused specialist(s): {', '.join(paused)}.")
    except Exception:
        pass

    if alerts:
        text = f"Actionable Alerts ({len(alerts)}):\n" + "\n".join(f"! {a}" for a in alerts)
    else:
        text = "All clear — no pending approvals, overdue follow-ups, or failed flows."
    return {"ok": True, "count": len(alerts), "alerts": alerts, "text": text}
