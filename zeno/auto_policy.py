"""Opt-in, strict auto-approve policy engine for low-risk dropshipping actions.

Default is OFF. Only explicitly allow-listed low-risk actions may ever qualify;
refunds, chargebacks, payments, transfers, ad spend, supplier purchases, and
arbitrary outbound emails/messages are always rejected. Always honors
``memory.automation_paused()`` and keeps an append-only audit trail with
one-time undo tokens and optional idempotency keys.
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
import re
import sqlite3
import secrets
import time
from typing import Any

from .operator_desk import money
from .private_text import mask_secrets

ALLOWED_ACTIONS = frozenset({"draft_tracking_reply", "hold_out_of_stock_order"})
ACTION_LABELS = {
    "draft_tracking_reply": "Draft tracking replies",
    "hold_out_of_stock_order": "Block completion of out-of-stock orders in Zeno",
}
MAX_DAILY_CAP = 50
MAX_ORDER_VALUE_CAP = Decimal("500.00")
DEFAULT_DAILY_CAP = 5
DEFAULT_ORDER_VALUE = Decimal("100.00")
_UNSET = object()
_MONEY_RE = re.compile(r"\d{1,12}(?:\.\d{1,2})?", re.ASCII)
_CCY_RE = re.compile(r"[A-Z]{3}", re.ASCII)
_DDL_STATEMENTS = (
    """CREATE TABLE IF NOT EXISTS auto_policy (
        id INTEGER PRIMARY KEY CHECK (id=1),
        enabled INTEGER NOT NULL DEFAULT 0,
        actions TEXT NOT NULL DEFAULT '[]',
        max_per_day INTEGER NOT NULL DEFAULT 5,
        max_order_value TEXT NOT NULL DEFAULT '100.00',
        currency TEXT NOT NULL DEFAULT 'USD',
        updated_at REAL NOT NULL DEFAULT 0
    )""",
    """CREATE TABLE IF NOT EXISTS auto_policy_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        day TEXT NOT NULL,
        action TEXT NOT NULL,
        reference TEXT NOT NULL DEFAULT '',
        order_value TEXT NOT NULL DEFAULT '0.00',
        currency TEXT NOT NULL DEFAULT 'USD',
        summary TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL,
        undo_token TEXT UNIQUE NOT NULL,
        idempotency_key TEXT UNIQUE,
        created_at REAL NOT NULL,
        undone_at REAL
    )""",
    "CREATE INDEX IF NOT EXISTS idx_auto_policy_log_day ON auto_policy_log(day, status)",
)


class PolicyError(ValueError):
    """Raised when an auto-approve policy input or undo request is invalid."""


def _table_exists(db, name: str) -> bool:
    return db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=? LIMIT 1",
        (name,),
    ).fetchone() is not None


def _ensure_schema(db) -> bool:
    """Create/migrate schema inside the caller's transaction; return True if DDL ran."""
    did_ddl = False
    if not (_table_exists(db, "auto_policy") and _table_exists(db, "auto_policy_log")):
        for stmt in _DDL_STATEMENTS:
            db.execute(stmt)
        did_ddl = True
    else:
        cols = {row[1] for row in db.execute("PRAGMA table_info(auto_policy_log)").fetchall()}
        if "idempotency_key" not in cols:
            try:
                db.execute("ALTER TABLE auto_policy_log ADD COLUMN idempotency_key TEXT")
                did_ddl = True
            except sqlite3.OperationalError:
                cols = {row[1] for row in db.execute("PRAGMA table_info(auto_policy_log)").fetchall()}
                if "idempotency_key" not in cols:
                    raise
            db.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_auto_policy_log_idem "
                "ON auto_policy_log(idempotency_key)"
            )
            did_ddl = True
    if not any(c[1]=="request_hash" for c in db.execute("PRAGMA table_info(auto_policy_log)")):
        db.execute("ALTER TABLE auto_policy_log ADD COLUMN request_hash TEXT")
        did_ddl=True
    db.execute("INSERT OR IGNORE INTO auto_policy(id) VALUES(1)")
    return did_ddl


def _day_bucket(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).date().isoformat()


def _parse_money(value: Any, label: str, *, cap: Decimal | None = None) -> Decimal:
    if isinstance(value, bool) or value is None:
        raise PolicyError(f"Invalid {label}.")
    raw = str(value).strip()
    if not _MONEY_RE.fullmatch(raw):
        raise PolicyError(f"Use a non-negative finite {label} with at most two decimals.")
    try:
        dec = money(raw)
    except ValueError as exc:
        raise PolicyError(f"Invalid {label}.") from exc
    if cap is not None and dec > cap:
        raise PolicyError(f"{label} cannot exceed {cap:.2f}.")
    return dec.quantize(Decimal("0.01"))


def _safe_clip(text: str, limit: int) -> str:
    """Mask secrets without splitting a placeholder token mid-bracket."""
    masked = mask_secrets(str(text or ""))
    if len(masked) <= limit:
        return masked
    cut = masked[:limit]
    open_br = cut.rfind("[")
    if open_br != -1 and cut.find("]", open_br) == -1:
        end_br = masked.find("]", open_br)
        if end_br != -1 and end_br < limit + 32:
            return masked[: end_br + 1]
    return cut


def _default_payload() -> dict[str, Any]:
    return {
        "enabled": False,
        "actions": [],
        "allowed_actions": [
            {"id": key, "label": ACTION_LABELS[key]} for key in sorted(ALLOWED_ACTIONS)
        ],
        "max_per_day": DEFAULT_DAILY_CAP,
        "max_order_value": f"{DEFAULT_ORDER_VALUE:.2f}",
        "currency": "USD",
        "updated_at": 0.0,
        "today_used": 0,
        "remaining": DEFAULT_DAILY_CAP,
        "log": [],
    }


def _read_row(db, ts: float) -> dict[str, Any]:
    if not _table_exists(db, "auto_policy"):
        return _default_payload()
    row = db.execute(
        "SELECT enabled, actions, max_per_day, max_order_value, currency, updated_at "
        "FROM auto_policy WHERE id=1"
    ).fetchone()
    if row is None:
        return _default_payload()
    day = _day_bucket(ts)
    used = int(
        db.execute(
            "SELECT COUNT(*) FROM auto_policy_log WHERE day=? AND status='applied'",
            (day,),
        ).fetchone()[0]
    )
    logs = [
        {
            "id": r[0],
            "day": r[1],
            "action": r[2],
            "reference": r[3],
            "order_value": r[4],
            "currency": r[5],
            "summary": r[6],
            "status": r[7],
            "undo_token": r[8] if r[7] == "applied" else "",
            "created_at": r[9],
            "undone_at": r[10],
            "undoable": r[7] == "applied",
        }
        for r in db.execute(
            "SELECT id, day, action, reference, order_value, currency, summary, status, "
            "undo_token, created_at, undone_at FROM auto_policy_log WHERE status='applied' OR "
            "id IN (SELECT id FROM auto_policy_log ORDER BY id DESC LIMIT 50) ORDER BY id DESC"
        ).fetchall()
    ]
    actions = [a for a in json.loads(row[1]) if a in ALLOWED_ACTIONS]
    return {
        "enabled": bool(row[0]),
        "actions": actions,
        "allowed_actions": [
            {"id": key, "label": ACTION_LABELS[key]} for key in sorted(ALLOWED_ACTIONS)
        ],
        "max_per_day": int(row[2]),
        "max_order_value": str(row[3]),
        "currency": str(row[4]),
        "updated_at": float(row[5]),
        "today_used": used,
        "remaining": max(0, int(row[2]) - used),
        "log": logs,
    }


def get_policy(memory, *, now: float | None = None) -> dict[str, Any]:
    ts = time.time() if now is None else float(now)
    with memory._lock:
        data = _read_row(memory.conn, ts)
        data["paused"] = memory.automation_paused() is True
    return data


def update_policy(
    memory,
    *,
    enabled: Any = _UNSET,
    actions: Any = _UNSET,
    max_per_day: Any = _UNSET,
    max_order_value: Any = _UNSET,
    currency: Any = _UNSET,
    now: float | None = None,
) -> dict[str, Any]:
    ts = time.time() if now is None else float(now)
    with memory._lock:
        if memory.conn.in_transaction:
            raise PolicyError("An active database transaction must finish before updating auto-approve policy.")
        with memory.conn as db:
            db.execute("BEGIN IMMEDIATE")
            _ensure_schema(db)
            current = _read_row(db, ts)

            new_enabled = current["enabled"] if enabled is _UNSET else enabled
            if type(new_enabled) is not bool:
                raise PolicyError("enabled must be true or false.")

            if actions is _UNSET:
                new_actions = list(current["actions"])
            else:
                if not isinstance(actions, (list, tuple, set)):
                    raise PolicyError("actions must be a list of allowed action names.")
                cleaned: list[str] = []
                for item in actions:
                    if not isinstance(item, str) or item not in ALLOWED_ACTIONS:
                        raise PolicyError(f"Action '{item}' is not eligible for auto-approval.")
                    if item not in cleaned:
                        cleaned.append(item)
                new_actions = cleaned

            new_cap = current["max_per_day"] if max_per_day is _UNSET else max_per_day
            if type(new_cap) is not int or not 0 <= new_cap <= MAX_DAILY_CAP:
                raise PolicyError(f"max_per_day must be an integer between 0 and {MAX_DAILY_CAP}.")

            new_val = (
                Decimal(current["max_order_value"])
                if max_order_value is _UNSET
                else _parse_money(max_order_value, "max_order_value", cap=MAX_ORDER_VALUE_CAP)
            )

            if currency is _UNSET:
                new_ccy = current["currency"]
            elif isinstance(currency, str):
                new_ccy = currency.strip().upper()
            else:
                raise PolicyError("Currency must be a three-letter ISO code.")
            if not _CCY_RE.fullmatch(new_ccy):
                raise PolicyError("Currency must be a three-letter ISO code.")

            db.execute(
                "UPDATE auto_policy SET enabled=?, actions=?, max_per_day=?, max_order_value=?, "
                "currency=?, updated_at=? WHERE id=1",
                (int(new_enabled), json.dumps(new_actions), new_cap, f"{new_val:.2f}", new_ccy, ts),
            )
            data = _read_row(db, ts)
            data["paused"] = memory.automation_paused() is True
    return data


def evaluate(
    memory,
    action: str,
    *,
    order_value: Any = "0",
    currency: str = "USD",
    reference: str = "",
    summary: str = "",
    idempotency_key: str | None = None,
    dry_run: bool = False,
    watch_revision: int | None = None,
    now: float | None = None,
) -> dict[str, Any]:
    ts = time.time() if now is None else float(now)
    day = _day_bucket(ts)
    if not isinstance(action, str) or action not in ALLOWED_ACTIONS:
        return {"allowed": False, "reason": "action_not_allowed"}
    if not isinstance(currency, str):
        return {"allowed": False, "reason": "invalid_currency"}
    req_ccy = currency.strip().upper()
    if not _CCY_RE.fullmatch(req_ccy):
        return {"allowed": False, "reason": "invalid_currency"}
    try:
        value = _parse_money(order_value, "order_value")
    except PolicyError:
        return {"allowed": False, "reason": "invalid_order_value"}
    if not isinstance(reference,str) or not isinstance(summary,str):
        return {"allowed":False,"reason":"invalid_reference"}
    fingerprint = hashlib.sha256(json.dumps([reference.strip(),summary.strip()]).encode()).hexdigest()
    safe_ref = _safe_clip(reference, 80)
    safe_sum = _safe_clip(summary, 200)
    idem = None
    if idempotency_key is not None:
        if not isinstance(idempotency_key, str):
            return {"allowed": False, "reason": "invalid_idempotency_key"}
        raw_idem = idempotency_key.strip()
        if not raw_idem or len(raw_idem) > 128:
            return {"allowed": False, "reason": "invalid_idempotency_key"}
        # Hash raw key so distinct secret-shaped keys never collapse via mask_secrets().
        idem = "sha256:" + hashlib.sha256(raw_idem.encode("utf-8")).hexdigest()

    with memory._lock:
        if memory.conn.in_transaction:
            return {"allowed": False, "reason": "transaction_busy"}
        with memory.conn as db:
            db.execute("BEGIN IMMEDIATE")
            if watch_revision is not None and memory.app_watch()[0] != watch_revision:
                return {"allowed":False,"reason":"watch_changed"}
            if memory.automation_paused() is True:
                return {"allowed": False, "reason": "automation_paused"}
            _ensure_schema(db)
            row = db.execute(
                "SELECT enabled, actions, max_per_day, max_order_value, currency "
                "FROM auto_policy WHERE id=1"
            ).fetchone()
            if row is None:
                return {"allowed": False, "reason": "policy_disabled"}
            enabled, actions_raw, max_day, max_val_raw, pol_ccy = row
            if idem is not None and not dry_run:
                existing = db.execute(
                    "SELECT id, status, undo_token, action, order_value, currency, request_hash "
                    "FROM auto_policy_log WHERE idempotency_key=?",
                    (idem,),
                ).fetchone()
                if existing:
                    used = int(
                        db.execute(
                            "SELECT COUNT(*) FROM auto_policy_log WHERE day=? AND status='applied'",
                            (day,),
                        ).fetchone()[0]
                    )
                    if (existing[3], existing[4], existing[5], existing[6]) != (action, f"{value:.2f}", req_ccy, fingerprint):
                        return {
                            "allowed": False,
                            "duplicate": True,
                            "reason": "duplicate_payload_mismatch",
                            "today_used": used,
                            "remaining": max(0, int(max_day) - used),
                        }
                    return {
                        "allowed": False,  # A receipt for a previous decision never authorizes another execution.
                        "duplicate": True,
                        "reason": "duplicate_idempotency_key",
                        "log_id": int(existing[0]),
                        "undo_token": existing[2] if existing[1] == "applied" else "",
                        "today_used": used,
                        "remaining": max(0, int(max_day) - used),
                    }
            if not enabled:
                return {"allowed": False, "reason": "policy_disabled"}
            if action not in set(json.loads(actions_raw)):
                return {"allowed": False, "reason": "action_not_allowed"}
            if req_ccy != pol_ccy:
                return {"allowed": False, "reason": "currency_mismatch"}
            if value > Decimal(max_val_raw):
                return {"allowed": False, "reason": "value_cap_exceeded"}
            used = int(
                db.execute(
                    "SELECT COUNT(*) FROM auto_policy_log WHERE day=? AND status='applied'",
                    (day,),
                ).fetchone()[0]
            )
            if used >= int(max_day):
                return {"allowed": False, "reason": "daily_cap_reached", "today_used": used, "remaining": 0}
            if dry_run:
                return {
                    "allowed": True,
                    "reason": "eligible_dry_run",
                    "today_used": used,
                    "remaining": int(max_day) - used,
                }
            token = secrets.token_hex(16)
            log_id = db.execute(
                "INSERT INTO auto_policy_log(day, action, reference, order_value, currency, summary, "
                "status, undo_token, idempotency_key, created_at, request_hash) VALUES(?,?,?,?,?,?,'applied',?,?,?,?)",
                (
                    day,
                    action,
                    safe_ref,
                    f"{value:.2f}",
                    req_ccy,
                    safe_sum,
                    token,
                    idem,
                    ts,
                    fingerprint,
                ),
            ).lastrowid
            new_used = used + 1
            return {
                "allowed": True,
                "reason": "auto_approved",
                "log_id": int(log_id),
                "undo_token": token,
                "today_used": new_used,
                "remaining": max(0, int(max_day) - new_used),
            }


def undo(memory, undo_token: Any, *, now: float | None = None) -> dict[str, Any]:
    if not isinstance(undo_token, str) or len(undo_token.strip()) < 16:
        raise PolicyError("Invalid undo token.")
    token = undo_token.strip()
    ts = time.time() if now is None else float(now)
    with memory._lock:
        if not _table_exists(memory.conn, "auto_policy_log"):
            raise PolicyError("Action was already undone or token is invalid.")
        if memory.conn.in_transaction:
            raise PolicyError("An active database transaction must finish before undoing an action.")
        with memory.conn as db:
            db.execute("BEGIN IMMEDIATE")
            _ensure_schema(db)
            cur = db.execute(
                "UPDATE auto_policy_log SET status='undone', undone_at=? "
                "WHERE undo_token=? AND status='applied'",
                (ts, token),
            )
            if cur.rowcount != 1:
                raise PolicyError("Action was already undone or token is invalid.")
            row = db.execute(
                "SELECT id, day, action, reference, status, undone_at "
                "FROM auto_policy_log WHERE undo_token=?",
                (token,),
            ).fetchone()
            pol_row = db.execute("SELECT max_per_day FROM auto_policy WHERE id=1").fetchone()
            pol_cap = int(pol_row[0]) if pol_row else DEFAULT_DAILY_CAP
            used = int(
                db.execute(
                    "SELECT COUNT(*) FROM auto_policy_log WHERE day=? AND status='applied'",
                    (_day_bucket(ts),),
                ).fetchone()[0]
            )
    return {
        "id": row[0],
        "day": row[1],
        "action": row[2],
        "reference": row[3],
        "status": row[4],
        "undone_at": row[5],
        "today_used": used,
        "remaining": max(0, pol_cap - used),
    }
