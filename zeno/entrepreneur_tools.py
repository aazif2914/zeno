"""Entrepreneur upgrades: invoices and follow-up digests.

Pure generators over plain dicts/lists (suites deal rows work unchanged).
Invoices render to a printable HTML file Zeno writes on request; the
digest turns suites.deal_due() rows into a short actionable briefing.
"""
from __future__ import annotations

import html
import time
import uuid
from decimal import Decimal, ROUND_HALF_UP
from math import isfinite
from datetime import date
from pathlib import Path


def invoice_totals(items, tax_pct: float = 0.0) -> dict:
    subtotal = 0.0
    lines = []
    for item in items or []:
        qty = float(item.get("qty") or 0)
        price = float(item.get("price") or 0)
        line_total = qty * price
        subtotal += line_total
        lines.append({"desc": str(item.get("desc") or ""), "qty": qty,
                      "price": price, "total": round(line_total, 2)})
    tax = subtotal * float(tax_pct or 0) / 100.0
    return {"lines": lines, "subtotal": round(subtotal, 2),
            "tax": round(tax, 2), "total": round(subtotal + tax, 2)}


def invoice_html(business: str, customer: str, items, *, tax_pct: float = 0.0,
                 invoice_no: str = "", date_str: str = "") -> str:
    totals = invoice_totals(items, tax_pct)
    rows = "".join(
        f"<tr><td>{html.escape(line['desc'])}</td><td>{line['qty']:g}</td>"
        f"<td>{line['price']:.2f}</td><td>{line['total']:.2f}</td></tr>"
        for line in totals["lines"])
    when = html.escape(date_str or date.today().isoformat())
    return (
        "<!doctype html><html><head><meta charset='utf-8'>"
        "<title>Invoice</title><style>"
        "body{font-family:system-ui,sans-serif;margin:40px;color:#111}"
        "table{border-collapse:collapse;width:100%}th,td{border:1px solid #ccc;padding:8px;text-align:left}"
        ".tot{text-align:right;margin-top:12px}</style></head><body>"
        f"<h1>Invoice {html.escape(invoice_no)}</h1>"
        f"<p><strong>{html.escape(business or 'Zeno Business')}</strong><br>"
        f"Billed to: {html.escape(customer or '')}<br>Date: {when}</p>"
        f"<table><tr><th>Description</th><th>Qty</th><th>Price</th><th>Amount</th></tr>{rows}</table>"
        f"<div class='tot'>Subtotal: {totals['subtotal']:.2f}<br>"
        f"Tax ({float(tax_pct or 0):g}%): {totals['tax']:.2f}<br>"
        f"<strong>Total: {totals['total']:.2f}</strong></div>"
        "</body></html>")


def invoice_from_spec(spec: str, out_dir: Path, *, business: str = "") -> dict:
    """Parse 'Customer | desc:qty:price; desc2:qty:price' and write the HTML."""
    text = " ".join(str(spec or "").split())
    customer, sep, items_part = text.partition("|")
    if not sep or not customer.strip() or not items_part.strip():
        return {"ok": False,
                "detail": "Format: `invoice <customer> | <desc>:<qty>:<price>; <desc2>:<qty>:<price>`"}
    items = []
    for chunk in items_part.split(";"):
        bits = [b.strip() for b in chunk.split(":")]
        if len(bits) != 3:
            return {"ok": False, "detail": f"Bad item {chunk.strip()!r} — use desc:qty:price."}
        try:
            items.append({"desc": bits[0], "qty": float(bits[1]), "price": float(bits[2])})
        except ValueError:
            return {"ok": False, "detail": f"Bad qty/price in {chunk.strip()!r}."}
    if not items:
        return {"ok": False, "detail": "Invoice needs at least one item."}
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d%H%M%S")
    path = out_dir / f"invoice-{stamp}.html"
    html_text = invoice_html(business, customer.strip(), items,
                             invoice_no=stamp)
    path.write_text(html_text, encoding="utf-8")
    totals = invoice_totals(items)
    return {"ok": True, "path": str(path),
            "text": f"Invoice saved: {path.name} — total {totals['total']:.2f} "
                    f"for {customer.strip()} ({len(items)} item(s))."}


def followup_digest(deals, today: str | None = None) -> dict:
    """Short actionable digest from suites.deal_due()-shaped dicts."""
    today_s = today or date.today().isoformat()
    rows = [d for d in (deals or []) if isinstance(d, dict)]
    overdue = [d for d in rows if str(d.get("due_date") or "") < today_s]
    due_today = [d for d in rows if str(d.get("due_date") or "") == today_s]
    upcoming = [d for d in rows if str(d.get("due_date") or "") > today_s]

    def line(d):
        bits = [str(d.get("name") or "deal")]
        if d.get("company"):
            bits.append(f"({d['company']})")
        if d.get("due_date"):
            bits.append(f"due {d['due_date']}")
        try:
            if float(d.get("value") or 0):
                bits.append(f"value {float(d['value']):.0f}")
        except (TypeError, ValueError):
            pass
        return " ".join(bits)

    parts = []
    if overdue:
        parts.append("Overdue:\n" + "\n".join(f"• {line(d)}" for d in overdue[:10]))
    if due_today:
        parts.append("Due today:\n" + "\n".join(f"• {line(d)}" for d in due_today[:10]))
    if upcoming:
        parts.append("Coming up:\n" + "\n".join(f"• {line(d)}" for d in upcoming[:5]))
    text = "\n".join(parts) if parts else "No follow-ups due. Pipeline is clear."
    return {"ok": True, "text": text,
            "data": {"overdue": len(overdue), "due_today": len(due_today),
                     "upcoming": len(upcoming)}}


def reorder_list(won_deals, *, days: int = 30, now: float | None = None) -> dict:
    """Won deals gone quiet for `days` → draft a reorder message per customer."""
    import time as _time

    now_ts = float(now if now is not None else _time.time())
    wait_days = max(1, int(days))
    rows = []
    for deal in won_deals or []:
        if not isinstance(deal, dict):
            continue
        try:
            age = (now_ts - float(deal.get("updated_at") or 0)) / 86400.0
        except (TypeError, ValueError):
            continue
        if age < wait_days:
            continue
        name = str(deal.get("name") or "there").strip()
        company = str(deal.get("company") or "").strip()
        who = f"{name}" + (f" ({company})" if company else "")
        try:
            value = float(deal.get("value") or 0)
        except (TypeError, ValueError):
            value = 0.0
        rows.append({**deal, "days_since": int(age), "who": who,
                     "draft": (f"Hello {name}, it's been {int(age)} days since your last "
                               f"order. Would you like to reorder? I can set it up for you.")})
    rows.sort(key=lambda r: r["days_since"], reverse=True)
    if not rows:
        text = f"No repeat customers due yet (no won deals quiet for {wait_days}+ days)."
    else:
        lines = [f"Reorder asks — {len(rows)} customer(s) quiet for {wait_days}+ days:"]
        for r in rows[:15]:
            value = f" last value {float(r.get('value') or 0):,.0f}" if r.get("value") else ""
            lines.append(f"• {r['who']} — {r['days_since']}d ago{value}")
            lines.append(f"  Draft: {r['draft']}")
        text = "\n".join(lines)
    return {"ok": True, "text": text, "rows": rows}


def quote_check(quote_rows, today: str | None = None) -> dict:
    """Open quotes expiring within a day (or already expired) + nudge drafts."""
    from datetime import date as _date

    today_d = _date.fromisoformat(today) if today else _date.today()
    rows = []
    for q in quote_rows or []:
        if not isinstance(q, dict) or q.get("status") != "open":
            continue
        try:
            until = _date.fromisoformat(str(q.get("valid_until") or ""))
            amount = float(q.get("amount") or 0)
        except ValueError:
            continue
        days_left = (until - today_d).days
        if days_left > 1:
            continue
        stage = "expired" if days_left < 0 else "expiring"
        customer = str(q.get("customer") or "there")
        if days_left < 0:
            draft = (f"Hello {customer}, our quote of {amount:,.0f} expired "
                     f"{-days_left} day(s) ago. Would you like a refreshed quote?")
        else:
            draft = (f"Hello {customer}, our quote of {amount:,.0f} is valid until "
                     f"{until.isoformat()}. Shall we confirm it today?")
        rows.append({**q, "days_left": days_left, "stage": stage, "draft": draft})
    rows.sort(key=lambda r: r["days_left"])
    if not rows:
        text = "No quotes expiring. All open quotes have validity left."
    else:
        lines = [f"Quotes needing attention: {len(rows)}"]
        for r in rows[:15]:
            when = ("expired" if r["days_left"] < 0 else
                    "expires today" if r["days_left"] == 0 else "expires tomorrow")
            lines.append(f"• #{r.get('id')} {r.get('customer')} — "
                         f"{float(r.get('amount') or 0):,.0f} ({when})")
            lines.append(f"  Draft: {r['draft']}")
        text = "\n".join(lines)
    return {"ok": True, "text": text, "rows": rows}


def _chase_message(customer: str, amount: float, stage: str, business: str = "") -> str:
    sign = f" — {business}" if business else ""
    if stage == "upcoming":
        return (f"Hello {customer}, a gentle reminder: invoice of {amount:,.0f} "
                f"is due shortly. Thank you{sign}.")
    if stage == "due_today":
        return (f"Hello {customer}, invoice of {amount:,.0f} is due today. "
                f"Please let us know once paid{sign}.")
    if stage == "overdue_7":
        return (f"Hello {customer}, our invoice of {amount:,.0f} is now a week "
                f"overdue. Could you please update us on payment today{sign}?")
    if stage == "overdue_14":
        return (f"Hello {customer}, this is a firm reminder: invoice of "
                f"{amount:,.0f} has been overdue for over two weeks. Please "
                f"clear it this week or call us to discuss{sign}.")
    return (f"Hello {customer}, invoice of {amount:,.0f} is overdue. "
            f"Please arrange payment at the earliest{sign}.")


def payment_chase(invoices, today: str | None = None, business: str = "") -> dict:
    """Bucket issued invoices and draft a chase message per invoice.

    Stages: upcoming (due within 3 days), due_today, overdue (with
    7-day and 14-day escalation drafts). Pure over suites.invoice_list rows.
    """
    from datetime import date as _date

    today_d = _date.fromisoformat(today) if today else _date.today()
    rows = []
    for inv in invoices or []:
        if not isinstance(inv, dict) or inv.get("status") == "paid":
            continue
        due_s = str(inv.get("due_date") or "")
        if not due_s:
            continue
        try:
            due_d = _date.fromisoformat(due_s)
            amount = float(inv.get("amount") or 0)
        except ValueError:
            continue
        days = (due_d - today_d).days
        if days > 3:
            continue
        if days > 0:
            stage = "upcoming"
        elif days == 0:
            stage = "due_today"
        elif days >= -14:
            stage = "overdue_7" if days <= -7 else "overdue"
        else:
            stage = "overdue_14"
        customer = str(inv.get("customer") or "there")
        rows.append({**inv, "days_to_due": days, "stage": stage,
                     "draft": _chase_message(customer, amount, stage, business)})
    order = {"overdue_14": 0, "overdue_7": 1, "overdue": 2, "due_today": 3, "upcoming": 4}
    rows.sort(key=lambda r: (order.get(r["stage"], 9), r["days_to_due"]))
    outstanding = round(sum(float(r.get("amount") or 0) for r in rows), 2)
    if not rows:
        text = "No payments need chasing today. All issued invoices are clear."
    else:
        lines = [f"Payment chase — {len(rows)} invoice(s) need attention, "
                 f"outstanding {outstanding:,.0f}:"]
        for r in rows:
            when = ("due today" if r["days_to_due"] == 0 else
                    f"due in {r['days_to_due']}d" if r["days_to_due"] > 0 else
                    f"{-r['days_to_due']}d overdue")
            lines.append(f"• #{r.get('id')} {r.get('customer')} — {float(r.get('amount') or 0):,.0f} ({when})")
            lines.append(f"  Draft: {r['draft']}")
        text = "\n".join(lines)
    return {"ok": True, "text": text,
            "data": {"rows": rows, "count": len(rows), "outstanding": outstanding}}


def days_of_cover(stock_qty: float, daily_sales: float, *, lead_time_days: int = 7) -> dict:
    """Compute inventory days of cover and reorder urgency."""
    stock = float(stock_qty)
    rate = float(daily_sales)
    lead = max(0, int(lead_time_days))
    if stock < 0 or rate < 0:
        raise ValueError("Stock quantity and daily sales must be non-negative.")
    if rate == 0:
        return {
            "ok": True,
            "days_cover": None,
            "status": "no_sales",
            "reorder_now": False,
            "text": f"Stock: {stock:g} units · No daily sales recorded (days of cover is N/A).",
        }
    cover = stock / rate
    reorder_now = cover <= lead
    status = "critical" if cover <= max(2, lead / 2) else ("reorder" if reorder_now else "healthy")
    verdict = "Reorder now." if reorder_now else "Healthy buffer."
    return {
        "ok": True,
        "days_cover": round(cover, 1),
        "lead_time_days": lead,
        "status": status,
        "reorder_now": reorder_now,
        "text": f"Days of cover: {cover:.1f} day(s) ({stock:g} in stock ÷ {rate:g}/day, lead time {lead}d). {verdict}",
    }


def draft_purchase_order(
    supplier: str,
    sku: str,
    qty: float,
    unit_cost: float,
    *,
    out_dir: Path | None = None,
    currency: str | None = None,
    data_dir: Path | None = None,
    due: str = "",
) -> dict:
    """Generate a printable Purchase Order HTML draft (never auto-sent)."""
    from .brand_profile import load_brand_profile

    sup = (supplier or "").strip()
    item = (sku or "").strip()
    q = float(qty)
    cost = float(unit_cost)
    if not sup or not item:
        raise ValueError("Supplier and SKU/item name are required.")
    if not all(isfinite(n) and n > 0 for n in (q,cost,q*cost)):
        raise ValueError("Quantity and unit cost must be greater than zero.")
    bp = load_brand_profile(data_dir)
    org = str(bp.get("org_name") or "ZenO Business").strip()
    cur = str(currency or bp.get("currency") or "USD").strip().upper()
    total = float((Decimal(str(qty))*Decimal(str(unit_cost))).quantize(Decimal("0.01"),rounding=ROUND_HALF_UP))
    stamp = time.strftime("%Y%m%d-%H%M%S")
    po_no = f"PO-{stamp}-{uuid.uuid4().hex[:8].upper()}"
    doc = (
        "<!doctype html><html><head><meta charset='utf-8'>"
        f"<title>{html.escape(po_no)}</title>"
        "<style>body{font-family:system-ui,sans-serif;max-width:720px;margin:40px auto;color:#111}"
        "table{width:100%;border-collapse:collapse;margin:20px 0}"
        "th,td{border:1px solid #d1d5db;padding:10px;text-align:left}</style></head><body>"
        f"<h1>PURCHASE ORDER {html.escape(po_no)}</h1>"
        f"<p><strong>From:</strong> {html.escape(org)}<br>"
        f"<strong>Supplier:</strong> {html.escape(sup)}<br>"
        f"<strong>Delivery due:</strong> {html.escape(due or 'Not specified')}<br>"
        f"<strong>Date:</strong> {date.today().isoformat()} · <em>Draft — review before sending</em></p>"
        f"<table><tr><th>Item / SKU</th><th>Qty</th><th>Unit Cost ({html.escape(cur)})</th><th>Total</th></tr>"
        f"<tr><td>{html.escape(item)}</td><td>{html.escape(str(qty))}</td><td>{cost:,.2f}</td><td>{total:,.2f}</td></tr></table>"
        f"<p><strong>Total ({html.escape(cur)}): {total:,.2f}</strong></p></body></html>"
    )
    saved_path = ""
    if out_dir is not None:
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        p = out_dir / f"{po_no}.html"
        with p.open("x", encoding="utf-8") as handle:
            handle.write(doc)
        saved_path = str(p)
    return {
        "ok": True,
        "po_no": po_no,
        "supplier": sup,
        "sku": item,
        "qty": q,
        "unit_cost": cost,
        "currency": cur,
        "total": total,
        "path": saved_path,
        "text": (
            f"Draft {po_no} for {sup}: {q:g} × {item} @ {cur} {cost:,.2f} = {cur} {total:,.2f}."
            + (f"\nSaved: {saved_path}" if saved_path else "")
        ),
    }
