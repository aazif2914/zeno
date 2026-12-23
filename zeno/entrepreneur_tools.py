"""Entrepreneur upgrades: invoices and follow-up digests.

Pure generators over plain dicts/lists (suites deal rows work unchanged).
Invoices render to a printable HTML file Zeno writes on request; the
digest turns suites.deal_due() rows into a short actionable briefing.
"""
from __future__ import annotations

import html
import time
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
