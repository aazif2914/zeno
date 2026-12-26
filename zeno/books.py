"""Accountant-ready P&L export: trades, invoices and expenses as clean CSV.

One command produces a dated folder of CSVs an accountant can open
directly: realized trading P&L, invoice income (paid only), expenses, and
a summary of the net. Fiscal year defaults to the Indian FY (Apr-Mar);
passing a label like "2024-25" exports any other year.
"""
from __future__ import annotations

import csv
import re
from datetime import date, datetime
from pathlib import Path


def fiscal_range(label: str = "", today: date | None = None) -> dict:
    """Resolve an FY label ("2025-26", "2025-2026", "fy25") or the current FY."""
    today = today or date.today()
    start_year = today.year if today.month >= 4 else today.year - 1
    text = (label or "").strip()
    if text:
        m = re.fullmatch(r"(?:fy\s*)?(\d{4})(?:\s*-\s*(\d{2,4}))?", text, re.I)
        if not m:
            raise ValueError(f'Unrecognized fiscal year {label!r}. Use e.g. "2024-25".')
        start_year = int(m.group(1))
    end_year = start_year + 1
    return {"start": f"{start_year}-04-01", "end": f"{end_year}-03-31",
            "label": f"{start_year}-{str(end_year)[2:]}"}


def _iso_from_epoch(value) -> str:
    try:
        return datetime.fromtimestamp(float(value)).date().isoformat()
    except (TypeError, ValueError, OSError):
        return ""


def _in_range(iso: str, start: str, end: str) -> bool:
    return bool(iso) and start <= iso <= end


def _write_csv(path: Path, header: list[str], rows: list[list]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(header)
        writer.writerows(rows)


def export_books(suite, out_dir: Path, label: str = "") -> dict:
    """Write trades/invoices/expenses/summary CSVs for one fiscal year."""
    try:
        rng = fiscal_range(label)
    except ValueError as error:
        return {"ok": False, "detail": str(error)}
    start, end = rng["start"], rng["end"]

    trade_rows, trading_pnl = [], 0.0
    for trade in suite.journal_all():
        if trade.get("status") != "closed" or trade.get("pnl") is None:
            continue
        when = _iso_from_epoch(trade.get("closed_at") or trade.get("created_at"))
        if not _in_range(when, start, end):
            continue
        pnl = float(trade["pnl"])
        trading_pnl += pnl
        trade_rows.append([when, trade["symbol"], trade["side"], trade["qty"],
                           trade["entry"], trade.get("exit_price") or "", round(pnl, 2),
                           trade.get("strategy") or ""])

    invoice_rows, income = [], 0.0
    for inv in suite.invoice_all():
        issued = _iso_from_epoch(inv.get("issued_at"))
        paid = _iso_from_epoch(inv.get("paid_at"))
        if inv.get("status") == "paid" and _in_range(paid, start, end):
            income += float(inv["amount"])
        if _in_range(issued, start, end) or _in_range(paid, start, end):
            invoice_rows.append([inv["id"], inv["customer"], round(float(inv["amount"]), 2),
                                 inv.get("due_date") or "", inv.get("status") or "",
                                 issued, paid or ""])

    expense_rows, expenses = [], 0.0
    for exp in suite.expense_list(start=start, end=end):
        amount = float(exp["amount"])
        expenses += amount
        expense_rows.append([exp["expense_date"], exp.get("category") or "general",
                             exp["description"], round(amount, 2)])

    net = round(trading_pnl + income - expenses, 2)
    folder = Path(out_dir) / f"zeno-books-{rng['label']}"
    folder.mkdir(parents=True, exist_ok=True)
    _write_csv(folder / "trades.csv",
               ["date", "symbol", "side", "qty", "entry", "exit", "pnl", "strategy"], trade_rows)
    _write_csv(folder / "invoices.csv",
               ["id", "customer", "amount", "due_date", "status", "issued_on", "paid_on"], invoice_rows)
    _write_csv(folder / "expenses.csv",
               ["date", "category", "description", "amount"], expense_rows)
    _write_csv(folder / "summary.csv", ["section", "item", "amount"], [
        ["trading", "realized_pnl", round(trading_pnl, 2)],
        ["income", "invoices_paid", round(income, 2)],
        ["expenses", "total", round(expenses, 2)],
        ["net", "trading+income-expenses", net],
    ])
    text = (
        f"Books export (FY {rng['label']}, {start} to {end}) → {folder}\n"
        f"• Trading P&L: {trading_pnl:+,.2f} ({len(trade_rows)} closed trade(s))\n"
        f"• Invoice income: {income:,.2f} ({sum(1 for r in invoice_rows if r[4] == 'paid')} paid invoice(s))\n"
        f"• Expenses: -{expenses:,.2f} ({len(expense_rows)} item(s))\n"
        f"• Net: {net:+,.2f}\n"
        "4 CSV files ready to hand to your accountant."
    )
    return {"ok": True, "dir": str(folder), "label": rng["label"],
            "totals": {"trading_pnl": round(trading_pnl, 2), "income": round(income, 2),
                       "expenses": round(expenses, 2), "net": net},
            "text": text}
