"""Earnings/event dates entered once -> day-before calendar alert.

Reuses the persistent workstation calendar (add_event/list_events), so
alerts fire through the existing scheduler/reminder plumbing instead of a
second notification system.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

PREFIX = "Earnings:"


def schedule_earnings(symbol: str, event_date: str, *, alert_days_before: int = 1,
                      hour: int = 9) -> dict:
    """Add a day-before alert for one symbol's results date."""
    sym = (symbol or "").strip().upper()[:20]
    if not sym:
        return {"ok": False, "detail": "Give a symbol: `earnings add AAPL | 2026-01-15`."}
    try:
        when = date.fromisoformat((event_date or "").strip())
    except ValueError:
        return {"ok": False, "detail": "Date must be YYYY-MM-DD."}
    alert_day = when - timedelta(days=max(0, int(alert_days_before)))
    target = datetime.combine(alert_day, time(hour=hour))
    secs = (target - datetime.now()).total_seconds()
    if secs <= 0:
        return {"ok": False, "detail": "That date is in the past."}
    from .workstation import add_event

    res = add_event(f"{PREFIX} {sym} on {when.isoformat()}", secs)
    if not res.get("ok"):
        return res
    return {"ok": True,
            "detail": (f"Earnings alert saved: {sym} results {when.isoformat()}, "
                       f"you get nudged {alert_day.isoformat()} at {hour:02d}:00.")}


def upcoming_earnings(limit: int = 10) -> list[dict]:
    from .workstation import list_events

    rows = [e for e in list_events(limit=200)
            if str(e.get("title", "")).startswith(PREFIX)]
    return rows[:max(1, int(limit))]
