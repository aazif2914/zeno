"""Read-only local operations risk & reorder tracker backed by problem_watch."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from .problem_watch import evaluate_problems

_PO_LIMIT = 200
_MAX_SCAN_ROWS = 5000
_BATCH_SIZE = 200


def build_ops_risks(
    memory,
    *,
    suite=None,
    require_invoices: bool = False,
    now: datetime | None = None,
    extra_snapshot: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Assemble local overdue POs and receivables into a ranked risk readout.

    Never claims 'no urgent risks' when any data source is unavailable or truncated.
    """
    ref = now if isinstance(now, datetime) else datetime.now(timezone.utc)
    if ref.tzinfo is None:
        ref = ref.replace(tzinfo=timezone.utc)

    snapshot: dict[str, Any] = {
        "invoices": list((extra_snapshot or {}).get("invoices") or []),
        "calendar_events": list((extra_snapshot or {}).get("calendar_events") or []),
        "inventory": list((extra_snapshot or {}).get("inventory") or []),
        "suppliers": list((extra_snapshot or {}).get("suppliers") or []),
        "messages": list((extra_snapshot or {}).get("messages") or []),
        "unavailable": [str(s) for s in ((extra_snapshot or {}).get("unavailable") or []) if s],
    }

    truncated = False
    supplier_error = False
    try:
        with memory._lock:
            open_found = 0
            scanned = 0
            offset = 0
            while open_found <= _PO_LIMIT and scanned < _MAX_SCAN_ROWS:
                rows = memory.conn.execute(
                    """
                    SELECT o.id, o.code, o.qty, o.due
                    FROM supplier_orders o
                    WHERE TRIM(o.due) != ''
                      AND EXISTS (
                        SELECT 1 FROM supplier_records c
                        WHERE c.order_id = o.id AND c.kind = 'confirm'
                      )
                    ORDER BY o.due ASC, o.id ASC
                    LIMIT ? OFFSET ?
                    """,
                    (_BATCH_SIZE, offset),
                ).fetchall()
                if not rows:
                    break
                offset += len(rows)
                for oid, code, raw_qty, due in rows:
                    scanned += 1
                    try:
                        entries = memory.conn.execute(
                            "SELECT kind, qty FROM supplier_records WHERE order_id=? AND kind IN ('receive','return')",
                            (oid,),
                        ).fetchall()
                        received = sum(
                            Decimal(q) * (1 if kind == "receive" else -1)
                            for kind, q in entries
                        )
                        if received >= Decimal(raw_qty):
                            continue
                        open_found += 1
                        if open_found > _PO_LIMIT:
                            truncated = True
                            break
                        snapshot["suppliers"].append({
                            "po": str(code),
                            "expected_date": str(due).strip(),
                            "status": "open",
                        })
                    except Exception:
                        supplier_error = True
                    if scanned >= _MAX_SCAN_ROWS:
                        break
                if len(rows) < _BATCH_SIZE:
                    break
                if scanned >= _MAX_SCAN_ROWS and open_found <= _PO_LIMIT:
                    truncated = True
    except Exception:
        supplier_error = True

    if supplier_error and "suppliers" not in snapshot["unavailable"]:
        snapshot["unavailable"].append("suppliers")

    if suite is not None and hasattr(suite, "receivables"):
        try:
            for rec in suite.receivables() or []:
                snapshot["invoices"].append({
                    "id": f"INV-{rec['id']}",
                    "due_date": rec.get("due_date"),
                    "paid": False,
                })
        except Exception:
            if "invoices" not in snapshot["unavailable"]:
                snapshot["unavailable"].append("invoices")
    elif require_invoices and "invoices" not in snapshot["unavailable"]:
        snapshot["unavailable"].append("invoices")

    report = evaluate_problems(snapshot, now=ref)
    items = report["items"]
    unavailable = report["unavailable"]
    is_partial = bool(unavailable) or truncated

    if items and unavailable:
        summary = (
            f"{len(items)} risk(s) detected; unavailable checks: {', '.join(unavailable)}. "
            "Do not treat unchecked sources as clear."
        )
    elif items and truncated:
        summary = (
            f"{len(items)} risk(s) detected in the earliest {_PO_LIMIT} open confirmed purchase orders; "
            "additional orders were not checked."
        )
    elif items:
        summary = f"{len(items)} local risk(s) need review."
    elif unavailable:
        summary = f"Checks unavailable ({', '.join(unavailable)}). Do not treat as all clear."
    elif truncated:
        summary = (
            f"No risks found in the earliest {_PO_LIMIT} open confirmed purchase orders; "
            "additional orders were not checked."
        )
    else:
        summary = "No urgent local risks detected."

    return {
        "status": "partial" if is_partial else "ok",
        "items": items,
        "observations": report.get("observations") or [],
        "unavailable": unavailable,
        "truncated": truncated,
        "summary": summary,
        "checked_at": ref.isoformat(),
    }
