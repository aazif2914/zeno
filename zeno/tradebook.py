"""Broker tradebook import: Zerodha / Upstox / generic CSV -> deduped fills.

Real broker exports are fills, not journal entries: they carry no stop, so
pushing them into the trade journal would fake risk data and corrupt R
analytics. Instead fills land in their own ledger (broker_fills) with a
stable fingerprint, so re-importing the same file adds nothing, and FIFO
matching turns them into honest realized P&L per symbol.
"""
from __future__ import annotations

import csv
import hashlib
import io
from collections import defaultdict, deque
from datetime import datetime

_ALIASES = {
    "symbol": ("symbol", "tradingsymbol", "instrument", "scrip", "ticker", "contract"),
    "side": ("trade_type", "transaction_type", "side", "type"),
    "qty": ("quantity", "qty", "traded_quantity", "filled_quantity", "trade_quantity"),
    "price": ("price", "trade_price", "average_price", "avg_price", "fill_price"),
    "date": ("trade_date", "order_execution_time", "exchange_timestamp", "date",
             "timestamp", "execution_time"),
    "trade_id": ("trade_id", "order_id", "execution_id"),
}
_DATE_FORMATS = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%d-%m-%Y %H:%M:%S", "%d-%m-%Y",
                 "%d/%m/%Y", "%Y/%m/%d")


def _norm_side(value: str) -> str:
    low = (value or "").strip().lower()
    if low in ("buy", "b", "bought"):
        return "buy"
    if low in ("sell", "s", "sold"):
        return "sell"
    return ""


def _parse_when(value: str) -> tuple[float, str]:
    """Return (sort key, display string) for a broker date cell."""
    raw = (value or "").strip()
    if not raw:
        return 0.0, ""
    cleaned = raw.replace("T", " ").split("+")[0].strip()
    cleaned = cleaned.split(".")[0].strip() if cleaned.count(":") >= 2 else cleaned
    for fmt in _DATE_FORMATS:
        try:
            dt = datetime.strptime(cleaned, fmt)
            return dt.timestamp(), dt.strftime("%Y-%m-%d %H:%M:%S" if ":" in cleaned else "%Y-%m-%d")
        except ValueError:
            continue
    return 0.0, raw


def _fingerprint(row: dict) -> str:
    if row.get("trade_id"):
        seed = f"{row['symbol']}|{row['side']}|{row['trade_id']}"
    else:
        seed = "|".join(str(row.get(k, "")) for k in
                        ("symbol", "side", "qty", "price", "traded_at"))
    return hashlib.sha1(seed.encode("utf-8")).hexdigest()


def parse_tradebook(text: str) -> dict:
    """Parse a broker CSV into normalized fills, ignoring unusable rows."""
    raw = (text or "").lstrip("\ufeff").strip()
    if not raw:
        return {"ok": False, "detail": "Empty tradebook."}
    reader = csv.DictReader(io.StringIO(raw))
    headers = {str(h or "").strip().lower(): h for h in (reader.fieldnames or [])}
    col = {}
    for field, aliases in _ALIASES.items():
        for alias in aliases:
            if alias in headers:
                col[field] = headers[alias]
                break
    missing = [f for f in ("symbol", "side", "qty", "price") if f not in col]
    if missing:
        return {"ok": False, "detail": (
            f"Not a broker tradebook CSV: missing column(s) {', '.join(missing)}. "
            "Zerodha/Upstox tradebooks contain symbol, trade_type, quantity, price.")}
    rows, ignored = [], 0
    for index, row in enumerate(reader):
        try:
            symbol = str(row.get(col["symbol"]) or "").strip().upper()
            side = _norm_side(str(row.get(col["side"]) or ""))
            qty = float(str(row.get(col["qty"]) or "0").replace(",", ""))
            price = float(str(row.get(col["price"]) or "0").replace(",", ""))
        except (TypeError, ValueError):
            ignored += 1
            continue
        if not symbol or not side or qty <= 0 or price <= 0:
            ignored += 1
            continue
        when_key, traded_at = _parse_when(str(row.get(col.get("date", ""), "") or ""))
        fill = {"symbol": symbol, "side": side, "qty": qty, "price": price,
                "traded_at": traded_at, "when_key": when_key, "index": index,
                "trade_id": str(row.get(col.get("trade_id", ""), "") or "").strip()}
        fill["fingerprint"] = _fingerprint(fill)
        rows.append(fill)
    if not rows:
        return {"ok": False, "detail": "No usable fills found in the tradebook."}
    return {"ok": True, "rows": rows, "ignored": ignored}


def fifo_summary(fills) -> dict:
    """Match fills FIFO into realized P&L per symbol (longs and shorts)."""
    ordered = sorted((f for f in fills or [] if isinstance(f, dict)),
                     key=lambda f: (f.get("traded_at") or "", int(f.get("id") or 0)))
    lots: dict[str, deque] = defaultdict(deque)
    realized: dict[str, float] = defaultdict(float)
    trips: dict[str, int] = defaultdict(int)
    wins: dict[str, int] = defaultdict(int)
    for fill in ordered:
        try:
            symbol = str(fill["symbol"]).upper()
            qty = float(fill["qty"])
            price = float(fill["price"])
        except (KeyError, TypeError, ValueError):
            continue
        remaining = qty if fill.get("side") == "buy" else -qty
        book = lots[symbol]
        while book and abs(remaining) > 1e-9 and (book[0][0] > 0) != (remaining > 0):
            lot = book[0]
            matched = min(abs(lot[0]), abs(remaining))
            pnl = (price - lot[1]) * matched * (1 if lot[0] > 0 else -1)
            realized[symbol] += pnl
            trips[symbol] += 1
            if pnl > 0:
                wins[symbol] += 1
            lot[0] += matched if lot[0] < 0 else -matched
            remaining += matched if remaining < 0 else -matched
            if abs(lot[0]) < 1e-9:
                book.popleft()
        if abs(remaining) > 1e-9:
            book.append([remaining, price])
    open_positions = []
    for symbol, book in lots.items():
        total_qty = sum(lot[0] for lot in book)
        if abs(total_qty) < 1e-9:
            continue
        cost = sum(lot[0] * lot[1] for lot in book)
        open_positions.append({"symbol": symbol, "qty": round(total_qty, 4),
                               "avg_price": round(cost / total_qty, 4)})
    total_realized = round(sum(realized.values()), 2)
    total_trips = sum(trips.values())
    total_wins = sum(wins.values())
    return {
        "ok": True,
        "realized": total_realized,
        "round_trips": total_trips,
        "win_rate_pct": round(total_wins / total_trips * 100.0, 1) if total_trips else 0.0,
        "by_symbol": {s: {"realized": round(v, 2), "round_trips": trips[s]} for s, v in realized.items()},
        "open": open_positions,
    }


def import_tradebook(suite, text: str) -> dict:
    """Parse, dedupe into the ledger, and summarize the whole book."""
    parsed = parse_tradebook(text)
    if not parsed.get("ok"):
        return parsed
    imported = 0
    for row in parsed["rows"]:
        if suite.broker_fill_add(row["fingerprint"], row["symbol"], row["side"],
                                 row["qty"], row["price"], row["traded_at"],
                                 row["trade_id"]):
            imported += 1
    duplicates = len(parsed["rows"]) - imported
    stats = fifo_summary(suite.broker_fill_list(limit=5000))
    lines = [f"Tradebook: imported {imported} fill(s), skipped {duplicates} duplicate(s).",
             f"Realized P&L (FIFO): {stats['realized']:,.2f} over {stats['round_trips']} "
             f"round trip(s), win rate {stats['win_rate_pct']}%."]
    for symbol, info in sorted(stats["by_symbol"].items(),
                               key=lambda kv: kv[1]["realized"], reverse=True)[:5]:
        lines.append(f"• {symbol}: {info['realized']:+,.2f} ({info['round_trips']} trip(s))")
    for pos in stats["open"][:5]:
        lines.append(f"Open: {pos['symbol']} {pos['qty']:+g} @ {pos['avg_price']:g}")
    return {"ok": True, "imported": imported, "duplicates": duplicates,
            "ignored": parsed["ignored"], "stats": stats, "text": "\n".join(lines)}
