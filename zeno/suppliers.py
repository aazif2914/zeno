"""Local single-line purchase orders, delivery evidence and supplier bills.

Supplier costs are separate from customer invoices. No payment or inventory API.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
import re
import time

from .actions import ActionResult
from .app_changes import _stamp
from .mail_conversation import result
from .operator_desk import money
from .private_text import mask_secrets


class ReviewError(Exception):
    pass


ORDER = r"(?:purchase order|po) #?(\d{1,12}|one|two|three|PO-[\w-]+)"
REF = r"([A-Za-z0-9][A-Za-z0-9._/-]{0,63})"
HELP = (
    "Try purchase order Northwind | SKU1 | 10 | 25 | USD | 2030-06-01. "
    "Then confirm purchase order 1, receive 8 for purchase order 1 reference GR1, "
    "or supplier invoice INV1 for purchase order 1 quantity 10 total USD 250."
)


def is_command(line):
    return bool(
        re.match(
            r"(?:purchase order|po draft|show purchase orders|show outstanding deliveries|show supplier issues|supplier (?:invoice|credit|receipt|return)"
            r"|(?:confirm|reconcile) (?:purchase order|po)\b|(?:receive|return) \S+ for (?:purchase order|po)"
            r"|draft supplier follow[ -]?up)\b",
            line,
            re.I,
        )
    )


def _positive(value):
    amount = money(value)
    if amount <= 0:
        raise ReviewError("Enter a positive amount or quantity.")
    return amount


def _cost(qty, price):
    return (qty * price).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _draft(memory, text):
    from .brand_profile import load_brand_profile
    from .entrepreneur_tools import draft_purchase_order

    fields = [s.strip() for s in text.split("|")]
    if len(fields) not in (4, 5, 6):
        raise ReviewError(HELP)
    name, sku, q, p = fields[:4]
    if not name or not sku or max(len(name), len(sku)) > 120:
        raise ReviewError("Enter a supplier and one SKU.")
    root = memory.db_path.parent
    currency = (
        fields[4] if len(fields) >= 5 else load_brand_profile(root).get("currency") or "USD"
    ).upper()
    if not re.fullmatch("[A-Z]{3}", currency):
        raise ReviewError("Use a three-letter currency code.")
    due = date.fromisoformat(fields[5]).isoformat() if len(fields) == 6 else ""
    qty, price = _positive(q), _positive(p)
    if _cost(qty, price) <= 0:
        raise ReviewError("The line total must be at least 0.01.")
    folder = root / "purchase_orders"
    if folder.resolve().parent != root.resolve():
        raise ReviewError("Check the purchase order directory.")
    doc = draft_purchase_order(
        name, sku, qty, price, out_dir=folder, data_dir=root, currency=currency, due=due
    )
    try:
        with memory._lock, memory.conn as db:
            key = db.execute(
                "INSERT INTO supplier_orders(code,supplier,sku,qty,unit_cost,currency,due,created_at) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (doc["po_no"], name, sku, str(qty), str(price), currency, due, time.time()),
            ).lastrowid
    except Exception:
        Path(doc["path"]).unlink(missing_ok=True)
        raise
    return result(
        f"Purchase order #{key} · "
        + doc["text"]
        + f"\nIf already placed, say Confirm purchase order {key}.",
        spoken=f"Purchase order {key} is a local draft. Nothing sent.",
        operation="supplier.draft",
    )


def _load(db, key):
    ident = {"one": "1", "two": "2", "three": "3"}.get(str(key).lower(), str(key))
    order = db.execute(
        "SELECT * FROM supplier_orders WHERE id=? OR code=?", (ident, ident.upper())
    ).fetchone()
    if not order:
        raise ReviewError("Unknown purchase order. Say Show purchase orders.")
    entries = [
        dict(r)
        for r in db.execute(
            "SELECT * FROM supplier_records WHERE order_id=? ORDER BY id", (order["id"],)
        )
    ]
    return dict(order), entries


def _heading(order):
    return f"PO #{order['id']} · {order['supplier']} · {order['sku']}"


def _summary(order, entries):
    qty, price = Decimal(order["qty"]), Decimal(order["unit_cost"])
    unit = order["currency"]
    received = billed = charges = Decimal(0)
    issues = []
    confirmed = False
    for entry in entries:
        kind = entry["kind"]
        units = Decimal(entry["qty"])
        if kind == "confirm":
            confirmed = True
        elif kind in ("receive", "return"):
            received += units if kind == "receive" else -units
        elif kind in ("invoice", "credit"):
            amount = Decimal(entry["total"])
            sign = 1 if kind == "invoice" else -1
            billed += sign * units
            charges += sign * amount
            delta = amount - _cost(units, price)
            if delta:
                issues.append(f"{entry['reference']} price difference {unit} {delta:+.2f}")
    if not confirmed:
        issues.append("Draft only. Order placement unconfirmed")
    if received != qty:
        gap = qty - received
        issues.append(f"{abs(gap):f} units " + ("outstanding" if gap > 0 else "over-delivered"))
        if gap > 0 and confirmed and order["due"] and date.fromisoformat(order["due"]) < date.today():
            issues.append("Delivery overdue")
    if billed != received:
        gap = billed - received
        issues.append(
            f"{abs(gap):f} units " + ("billed beyond receipts" if gap > 0 else "received but unbilled")
        )
    if not any(r["kind"] == "invoice" for r in entries):
        issues.append("No invoice recorded")
    expected = _cost(received, price)
    if charges != expected:
        issues.append(f"Net billed minus received value {unit} {charges-expected:+.2f}")
    state = "Review needed" if issues else "Matched"
    lines = [
        f"{_heading(order)} · {state}",
        f"Ordered {qty} at {unit} {price:.2f} · due {order['due'] or 'unknown'}",
        f"Net received {received} · net billed {billed} · {unit} {charges:.2f}",
        *issues,
    ]
    return lines, issues, confirmed


def _validate(order, entries, data):
    kind = data["kind"]
    confirmed = any(r["kind"] == "confirm" for r in entries)
    if confirmed == (kind == "confirm"):
        raise ReviewError("Confirm the order once before recording supplier activity.")
    if kind in ("return", "credit"):
        positive = {"return": "receive", "credit": "invoice"}[kind]
        rows = [r for r in entries if r["kind"] in (kind, positive)]
        for field in ("qty", "total"):
            available = sum(Decimal(r[field]) * (1 if r["kind"] == positive else -1) for r in rows)
            if Decimal(data[field]) > available:
                raise ReviewError("The adjustment exceeds the recorded quantity or total.")


def _review(brain, key, kind, ref="", qty="0", total="0", currency=None):
    memory = brain.memory
    with memory._lock:
        order, entries = _load(memory.conn, key)
    if currency and currency.upper() != order["currency"]:
        raise ReviewError("Invoice currency differs from the order. No conversion or record made.")
    data = dict(
        order=order["id"],
        kind=kind,
        reference=ref.upper() or order["code"],
        qty=str(Decimal(qty)),
        total=f"{Decimal(total):.2f}",
        snapshot=_stamp(order, entries),
    )
    _validate(order, entries, data)
    detail = _heading(order) + f"\n{kind.title()} {data['reference']} · "
    if kind == "confirm":
        detail += f"Record already placed order for {order['qty']} at {order['currency']} {order['unit_cost']} each."
    else:
        detail += f"{qty} units"
        if currency:
            detail += f" · {order['currency']} {data['total']} merchandise only"
    detail += "\nLocal record only. No order sent, payment or stock update."
    request = brain._request_approval("supplier_record", detail, data)
    answer = result(
        detail + "\n" + str(request), request.status, spoken=str(request), operation="supplier.review"
    )
    answer.approval_id = request.approval_id
    return answer


def execute(memory, aid, data):
    try:
        with memory._lock, memory.conn as db:
            db.execute("BEGIN IMMEDIATE")
            order, entries = _load(db, data["order"])
            vendor = order["supplier"].casefold()
            prior = db.execute(
                "SELECT order_id,qty,total FROM supplier_records WHERE vendor=? AND kind=? AND reference=?",
                (vendor, data["kind"], data["reference"]),
            ).fetchone()
            if prior:
                if (prior[0], Decimal(prior[1]), prior[2]) == (
                    order["id"],
                    Decimal(data["qty"]),
                    data["total"],
                ):
                    return ActionResult("Already recorded. No duplicate added.", "done")
                raise ReviewError(
                    "This supplier reference conflicts with an existing record. Nothing added."
                )
            if data["snapshot"] != _stamp(order, entries):
                raise ReviewError(
                    "The purchase order changed. Reconcile it and request a fresh review."
                )
            _validate(order, entries, data)
            db.execute(
                "INSERT INTO supplier_records(order_id,vendor,kind,reference,qty,total,approval_id,created_at) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (
                    order["id"],
                    vendor,
                    data["kind"],
                    data["reference"],
                    data["qty"],
                    data["total"],
                    aid,
                    time.time(),
                ),
            )
            lines, issues, _ = _summary(*_load(db, order["id"]))
        return ActionResult(
            f"Recorded {data['kind']} for PO #{order['id']}. "
            + ("Review needed." if issues else "Matched."),
            "done",
        )
    except ReviewError as exc:
        return ActionResult(str(exc), "failed")


def _followup(brain, order, entries, address):
    from . import google_workspace as google

    lines, issues, confirmed = _summary(order, entries)
    if not confirmed or not issues:
        raise ReviewError("A follow-up needs a confirmed purchase order with a discrepancy.")
    body = (
        f"Please check {order['code']} for {order['sku']}.\n"
        + "\n".join(issues)
        + "\nPlease confirm quantities, delivery timing and any invoice adjustments."
    )
    if not address:
        return result(
            body
            + "\nTo create a Gmail draft, repeat the request followed by 'to' and a verified address.",
            spoken="The proposed follow-up is on screen.",
            operation="supplier.followup",
        )
    if not google.status()["configured"]:
        raise ReviewError("Connect Workspace with Gmail draft permission before preparing a draft.")
    draft = google.bind_draft(dict(to=address, subject=f"Please check {order['code']}", message=body))
    data = dict(order=order["id"], snapshot=_stamp(order, entries), draft=draft)
    pending = brain._request_approval(
        "supplier_followup",
        _heading(order) + f"\nCreate Gmail draft for {address}\n{draft['subject']}\n{body}",
        data,
    )
    answer = result(
        str(pending) + " Draft only. No message will be sent.",
        pending.status,
        operation="supplier.followup",
    )
    answer.approval_id = pending.approval_id
    return answer


def execute_followup(memory, data):
    from . import google_workspace as google

    with memory._lock:
        if _stamp(*_load(memory.conn, data["order"])) != data["snapshot"]:
            return ActionResult("Supplier records changed. Reconcile before drafting again.", "failed")
    try:
        return ActionResult(google.create_draft(data["draft"]), "done")
    except ValueError:
        return ActionResult(
            "Check the Workspace account and draft permission. Request a fresh review.", "failed"
        )
    except Exception:
        return ActionResult("Draft unconfirmed. Check Gmail Drafts before retrying.", "partial")


def handle(brain, line):
    if not is_command(line):
        return None
    try:
        if mask_secrets(line) != line:
            raise ReviewError("Remove private credentials from the request.")
        memory = brain.memory
        m = re.fullmatch(r"(?:purchase order|po draft) (.+)", line, re.I)
        if m:
            return _draft(memory, m[1])
        if line.lower() in ("show supplier issues", "show purchase orders", "show outstanding deliveries"):
            with memory._lock:
                rows = memory.conn.execute(
                    "SELECT id FROM supplier_orders ORDER BY id DESC LIMIT 51"
                ).fetchall()
                records = [_load(memory.conn, row[0]) for row in rows[:50]]
                reports = [_summary(*record) for record in records]
            if line.lower() == "show outstanding deliveries":
                items = []
                for (order, entries), (_, _, confirmed) in zip(records, reports):
                    received = sum(Decimal(e["qty"]) * (1 if e["kind"] == "receive" else -1)
                                   for e in entries if e["kind"] in ("receive", "return"))
                    missing = Decimal(order["qty"]) - received
                    if confirmed and missing > 0:
                        items.append(f"{_heading(order)} · {missing:f} outstanding · due {order['due'] or 'unknown'}")
                summary = f"{len(items)} confirmed orders still awaiting delivery among {len(records)} recent orders."
                return result("\n".join([summary, *items]), spoken=summary,
                              operation="supplier.delivery", count=len(items))
            items = [
                " · ".join([lines[0], *issues])
                for lines, issues, _ in reports
                if issues or line.lower() == "show purchase orders"
            ]
            summary = f"{len(items)} results from {len(reports)} recent purchase orders."
            if len(rows) > 50:
                summary += " Older orders are outside this view."
            return result(
                "\n".join([summary, *items]),
                spoken=summary,
                operation="supplier.list",
                count=len(items),
            )
        m = re.fullmatch(r"(confirm|reconcile) " + ORDER, line, re.I)
        if m:
            if m[1].lower() == "confirm":
                return _review(brain, m[2], "confirm")
            with memory._lock:
                order, entries = _load(memory.conn, m[2])
            lines, issues, _ = _summary(order, entries)
            lines.extend(
                f"{r['kind']} · {r['reference']} · {r['qty']} units"
                for r in entries
                if r["kind"] != "confirm"
            )
            return result(
                "\n".join(lines),
                spoken=(
                    "Review needed. Check the differences on screen."
                    if issues
                    else "The order, receipts and bill match."
                ),
                operation="supplier.reconcile",
                count=len(issues),
            )
        m = re.fullmatch(r"(receive|return) (\S+) for " + ORDER + r" reference " + REF, line, re.I)
        if m:
            return _review(brain, m[3], m[1].lower(), m[4], _positive(m[2]))
        m = re.fullmatch(
            r"supplier (invoice|credit) "
            + REF
            + r" for "
            + ORDER
            + r" quantity (\S+) total ([a-z]{3}) (\S+)",
            line,
            re.I,
        )
        if m:
            return _review(brain, m[3], m[1].lower(), m[2], _positive(m[4]), _positive(m[6]), m[5])
        m = re.fullmatch(r"draft supplier follow[ -]?up for " + ORDER + r"(?: to (\S+))?", line, re.I)
        if m:
            with memory._lock:
                order, entries = _load(memory.conn, m[1])
            return _followup(brain, order, entries, m[2])
        return result(HELP, "clarify", operation="supplier.help")
    except ReviewError as exc:
        return result(str(exc), "failed", operation="supplier.check")
    except (ValueError, ArithmeticError, OSError):
        return result(
            "Check the supplier, reference, quantity, date and amounts. " + HELP,
            "failed",
            operation="supplier.check",
        )
