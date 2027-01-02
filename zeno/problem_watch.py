"""Pure read-only evaluator for Milestone D proactive risks and alert-quality metrics.

No network access, no model calls, and no external writes. Separates verified
facts, rule triggers, and estimates, and refuses to infer churn or shortages
from three rising samples alone.
"""

from __future__ import annotations

from datetime import datetime, timezone
import math
import statistics
from typing import Any


def _is_num(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _date_in_tz(value: Any, tz) -> tuple[datetime, object] | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    if len(raw) == 10 and raw[4] == "-" and raw[7] == "-":
        dt = _parse_dt(raw, default_tz=tz)
        return (dt, dt.date()) if dt else None
    dt = _parse_dt(raw, default_tz=tz)
    return (dt, dt.astimezone(tz).date()) if dt else None


def _parse_dt(value: Any, *, default_tz=timezone.utc) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=default_tz)
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=default_tz)


def evaluate_problems(
    snapshot: dict[str, Any],
    *,
    now: datetime | None = None,
    unanswered_hours: int = 24,
) -> dict[str, Any]:
    """Rank actionable personal/business problems in priority order with source metadata."""
    ref = _parse_dt(now) or datetime.now(timezone.utc)
    today = ref.date()
    detected_at = ref.isoformat()
    unavailable = [str(s) for s in (snapshot.get("unavailable") or []) if s]
    items: list[dict[str, Any]] = []
    observations: list[str] = []

    # 1. Overdue invoices (verified fact)
    for inv in snapshot.get("invoices") or []:
        if inv.get("paid"):
            continue
        parsed_due = _date_in_tz(inv.get("due_date"), ref.tzinfo)
        if parsed_due is not None and parsed_due[1] < today:
            due_dt, due_day = parsed_due
            days = (today - due_day).days
            rec_id = str(inv.get("id") or "unknown")
            items.append({
                "category": "overdue_invoices",
                "priority": 1,
                "kind": "fact",
                "record_id": rec_id,
                "event_at": due_dt.isoformat(),
                "detected_at": detected_at,
                "why": f"Invoice {rec_id} is {days} day(s) past due ({due_day.isoformat()}).",
                "uncertainty": "Verify bank/payment receipts before sending a reminder.",
                "next_step": "Review the invoice and draft a payment follow-up for approval.",
                "requires_review": True,
            })

    # 2. Calendar conflicts (verified fact)
    by_id: dict[str, tuple[datetime, datetime, str]] = {}
    anon_spans: list[tuple[datetime, datetime, str]] = []
    for ev in snapshot.get("calendar_events") or []:
        if ev.get("status") == "cancelled":
            continue
        start_dt = _parse_dt(ev.get("start"), default_tz=ref.tzinfo)
        end_dt = _parse_dt(ev.get("end"), default_tz=ref.tzinfo)
        if start_dt and end_dt and end_dt > start_dt:
            ev_id = str(ev.get("id") or "").strip()
            if ev_id:
                by_id[ev_id] = (start_dt, end_dt, ev_id)
            else:
                anon_spans.append((start_dt, end_dt, "event"))
    spans = sorted([*by_id.values(), *anon_spans], key=lambda row: (row[0], row[1], row[2]))
    for i in range(len(spans)):
        sa, ea, ida = spans[i]
        for j in range(i + 1, len(spans)):
            sb, _eb, idb = spans[j]
            if sb >= ea:
                break
            items.append({
                "category": "calendar_conflicts",
                "priority": 2,
                "kind": "fact",
                "record_id": f"{ida}+{idb}",
                "event_at": sb.isoformat(),
                "detected_at": detected_at,
                "why": f"Events {ida} and {idb} overlap starting {sb.isoformat()}.",
                "uncertainty": "Does not inspect attendee availability or travel time.",
                "next_step": "Choose which meeting to keep or propose a reschedule for review.",
                "requires_review": True,
            })

    # 3. Inventory coverage using sales rate and lead time (estimate)
    for sku in snapshot.get("inventory") or []:
        stock = sku.get("stock")
        daily_sales = sku.get("daily_sales")
        lead_time = sku.get("lead_time_days")
        if _is_num(stock) and _is_num(daily_sales) and daily_sales > 0 and _is_num(lead_time):
            cover = stock / daily_sales
            if cover <= lead_time:
                rec_id = str(sku.get("sku") or "unknown")
                items.append({
                    "category": "inventory_coverage",
                    "priority": 3,
                    "kind": "estimate",
                    "record_id": rec_id,
                    "event_at": detected_at,
                    "detected_at": detected_at,
                    "why": (
                        f"{rec_id} covers ~{cover:.1f} day(s) at {daily_sales}/day "
                        f"versus {lead_time}-day supplier lead time."
                    ),
                    "uncertainty": "Estimate assumes steady sales rate and unchanged supplier lead time.",
                    "next_step": "Verify physical stock and draft a reorder for approval.",
                    "requires_review": True,
                })

    # 4. Supplier delays (rule / fact)
    for po in snapshot.get("suppliers") or []:
        if str(po.get("status") or "").lower() in ("delivered", "received", "cancelled"):
            continue
        parsed_eta = _date_in_tz(po.get("expected_date"), ref.tzinfo)
        if parsed_eta is not None and parsed_eta[1] < today:
            eta, eta_day = parsed_eta
            days = (today - eta_day).days
            rec_id = str(po.get("po") or "unknown")
            items.append({
                "category": "supplier_delays",
                "priority": 4,
                "kind": "fact",
                "record_id": rec_id,
                "event_at": eta.isoformat(),
                "detected_at": detected_at,
                "why": f"Purchase order {rec_id} is {days} day(s) past expected date ({eta_day.isoformat()}).",
                "uncertainty": "Carrier scans or supplier messages may not be reflected yet.",
                "next_step": "Confirm delivery status and prepare a supplier check-in draft.",
                "requires_review": True,
            })

    # 5. Unanswered customer messages (rule)
    for msg in snapshot.get("messages") or []:
        if msg.get("answered"):
            continue
        recv = _parse_dt(msg.get("received_at"), default_tz=ref.tzinfo)
        if recv is None:
            continue
        age_h = (ref - recv).total_seconds() / 3600.0
        if age_h >= unanswered_hours:
            rec_id = str(msg.get("id") or "unknown")
            items.append({
                "category": "unanswered_messages",
                "priority": 5,
                "kind": "rule",
                "record_id": rec_id,
                "event_at": recv.isoformat(),
                "detected_at": detected_at,
                "why": f"Customer message {rec_id} has waited {age_h:.1f} hour(s) (threshold: {unanswered_hours}h).",
                "uncertainty": "A reply sent outside the monitored mailbox may not be visible.",
                "next_step": "Review the thread and approve a reply draft if needed.",
                "requires_review": True,
            })

    # Three rising daily sales samples are reported only as an observation — never churn/shortage.
    series = snapshot.get("sales_daily_3d")
    if (
        isinstance(series, (list, tuple))
        and len(series) == 3
        and all(type(v) is int and v >= 0 for v in series)
        and series[0] < series[1] < series[2]
    ):
        observations.append(
            f"Daily sales rose across 3 days ({series[0]} → {series[1]} → {series[2]}). "
            "Check stock against demand; this sample alone is not a confirmed trend."
        )

    items.sort(key=lambda row: (row["priority"], row["event_at"], row["record_id"]))
    status = "partial" if unavailable else "done"
    return {
        "status": status,
        "unavailable": unavailable,
        "items": items,
        "observations": observations,
    }


def measure_alert_quality(
    alerts: list[dict[str, Any]],
    outcomes: list[dict[str, Any]],
) -> dict[str, Any]:
    """Compare emitted alerts against known outcomes for misses, false alarms, duplicates, and delay."""
    outcome_map = {str(o["key"]): bool(o.get("urgent")) for o in outcomes if "key" in o}
    seen_alert_keys: set[str] = set()
    duplicates = 0
    delays: list[float] = []
    true_positives = 0
    false_alarms = 0

    for alert in alerts:
        key = str(alert.get("key") or "")
        if not key:
            continue
        if key in seen_alert_keys:
            duplicates += 1
            continue
        seen_alert_keys.add(key)
        if outcome_map.get(key):
            true_positives += 1
            ev_at = alert.get("event_at")
            det_at = alert.get("detected_at")
            if _is_num(ev_at) and _is_num(det_at) and det_at >= ev_at:
                delays.append(float(det_at - ev_at))
        else:
            false_alarms += 1

    urgent_keys = {k for k, urgent in outcome_map.items() if urgent}
    misses = len(urgent_keys - seen_alert_keys)
    return {
        "true_positives": true_positives,
        "misses": misses,
        "false_alarms": false_alarms,
        "duplicates": duplicates,
        "median_delay_s": float(statistics.median(delays)) if delays else None,
        "max_delay_s": float(max(delays)) if delays else None,
    }
