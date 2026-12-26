"""One-line printable HTML invoice draft generator (local draft only).

Looks up an optional matching client/deal in ZenO's WorkspaceSuite CRM and saves
a clean, escaped HTML invoice draft inside ``data/invoices/``. Never sends or
emails anything automatically.
"""
from __future__ import annotations

import datetime
import html
import re
from pathlib import Path


def _slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (text or "client").lower()).strip("-")
    return (s or "client")[:36]


def parse_amount(raw: str) -> tuple[float, str]:
    """Parse values like '$2,500', 'INR 12000', or '450.50'."""
    text = (raw or "").strip()
    currency = "USD"
    upper = text.upper()
    if "₹" in text or "INR" in upper or "RS" in upper:
        currency = "INR"
    elif "€" in text or "EUR" in upper:
        currency = "EUR"
    elif "£" in text or "GBP" in upper:
        currency = "GBP"
    elif "$" in text or "USD" in upper:
        currency = "USD"
    cleaned = re.sub(r"[^0-9.]", "", text)
    if not cleaned:
        raise ValueError("Invoice amount must contain a number.")
    value = float(cleaned)
    if value <= 0:
        raise ValueError("Invoice amount must be greater than zero.")
    return value, currency


def find_crm_match(suite, client_name: str) -> dict | None:
    """Case-insensitive substring match against WorkspaceSuite deals."""
    needle = (client_name or "").strip().lower()
    if not needle or suite is None or not hasattr(suite, "deal_list"):
        return None
    try:
        for deal in suite.deal_list(limit=200):
            hay = " ".join(
                str(deal.get(k) or "") for k in ("client", "company", "name", "contact", "email")
            ).lower()
            if needle in hay:
                return deal
    except Exception:
        return None
    return None


def draft_invoice(
    client: str,
    amount_raw: str,
    reason: str = "Services rendered",
    *,
    out_dir: Path,
    suite=None,
    due_days: int = 14,
) -> dict:
    """Create a printable HTML invoice draft and return its metadata + summary."""
    name = (client or "").strip()
    if not name:
        raise ValueError("Client name is required.")
    from .brand_profile import load_brand_profile

    bp = load_brand_profile()
    amt_text = (amount_raw or "").strip()
    if amt_text and not re.search(r"[₹$€£]|INR|USD|EUR|GBP|RS", amt_text, re.I):
        amt_text = f"{bp.get('currency', 'USD')} {amt_text}"
    amount, currency = parse_amount(amt_text)
    desc = (reason or "Services rendered").strip()[:240]
    sender_org = str(bp.get("org_name") or "").strip()
    sender_block = f'<div style="color:#4b5563;font-size:13px">From: {html.escape(sender_org)}</div>' if sender_org else ""

    crm = find_crm_match(suite, name)
    today = datetime.date.today()
    due = today + datetime.timedelta(days=max(1, int(due_days)))
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    inv_no = f"INV-{stamp}"

    symbol = {"USD": "$", "INR": "₹", "EUR": "€", "GBP": "£"}.get(currency, f"{currency} ")
    amount_fmt = f"{symbol}{amount:,.2f}"
    contact_line = ""
    if crm:
        extra = [str(crm.get(k)).strip() for k in ("contact", "email", "stage") if crm.get(k)]
        if extra:
            contact_line = " · ".join(extra)

    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{inv_no}-{_slug(name)}.html"

    doc = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(inv_no)} — {html.escape(name)}</title>
<style>
  body{{font-family:system-ui,-apple-system,sans-serif;max-width:720px;margin:40px auto;padding:0 24px;color:#111827;line-height:1.5}}
  header{{display:flex;justify-content:space-between;align-items:flex-start;border-bottom:2px solid #111827;padding-bottom:16px;margin-bottom:24px}}
  h1{{margin:0;font-size:24px;letter-spacing:.02em}}
  .badge{{display:inline-block;padding:2px 8px;border:1px solid #6b7280;border-radius:4px;font-size:12px;color:#374151;text-transform:uppercase}}
  table{{width:100%;border-collapse:collapse;margin:24px 0}}
  th,td{{padding:12px 8px;border-bottom:1px solid #e5e7eb;text-align:left}}
  th.num,td.num{{text-align:right}}
  .total td{{font-weight:700;font-size:18px;border-top:2px solid #111827;border-bottom:none}}
  footer{{margin-top:32px;font-size:13px;color:#6b7280}}
</style>
</head>
<body>
  <header>
    <div>
      <h1>INVOICE</h1>
      <span class="badge">Draft — review before sending</span>
      {sender_block}
    </div>
    <div style="text-align:right">
      <div><strong>{html.escape(inv_no)}</strong></div>
      <div>Issued: {today.isoformat()}</div>
      <div>Due: {due.isoformat()}</div>
    </div>
  </header>
  <section>
    <div><strong>Bill To:</strong> {html.escape(name)}</div>
    {f'<div style="color:#4b5563">{html.escape(contact_line)}</div>' if contact_line else ''}
  </section>
  <table>
    <thead><tr><th>Description</th><th class="num">Amount ({html.escape(currency)})</th></tr></thead>
    <tbody>
      <tr><td>{html.escape(desc)}</td><td class="num">{html.escape(amount_fmt)}</td></tr>
      <tr class="total"><td>Total Due</td><td class="num">{html.escape(amount_fmt)}</td></tr>
    </tbody>
  </table>
  <footer>Saved locally by ZenO. Review details and payment instructions before sharing with the client.</footer>
</body>
</html>
"""
    path.write_text(doc, encoding="utf-8")
    crm_note = " (matched CRM record)" if crm else " (no matching CRM record found)"
    return {
        "ok": True,
        "invoice_no": inv_no,
        "client": name,
        "amount": amount,
        "currency": currency,
        "reason": desc,
        "crm_matched": bool(crm),
        "path": str(path),
        "text": (
            f"Draft invoice {inv_no} created for {name}{crm_note}: {amount_fmt} — {desc}.\n"
            f"Due: {due.isoformat()}\n"
            f"Saved: {path}\n"
            "(Draft only — review before sending.)"
        ),
    }
