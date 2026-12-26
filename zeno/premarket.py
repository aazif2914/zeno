"""Pre-market brief: your symbols only, move since open, levels, news.

Pure formatting over already-fetched data: the Brain gathers quotes for
autotrader rule symbols and open journal positions, then this module
turns them into a two-minute read with distances to your levels.
"""
from __future__ import annotations

from datetime import date


def level_distance(price: float, level) -> str:
    """'2.1% above 250' for a price relative to one level ('' when unusable)."""
    if not level:
        return ""
    try:
        pct = (float(price) - float(level)) / float(level) * 100.0
    except (TypeError, ValueError, ZeroDivisionError):
        return ""
    side = "above" if pct >= 0 else "below"
    return f"{abs(pct):.1f}% {side}"


def compile_brief(entries, *, armed: bool = False, locked: bool = False,
                  limits: dict | None = None, today: str | None = None) -> str:
    lines = [f"Pre-market brief ({today or date.today().isoformat()})"]
    if locked:
        lines.append("Auto-trader: LOCKED (loss streak) — no alerts will execute.")
    elif armed:
        lim = ", ".join(f"{k}={v}" for k, v in (limits or {}).items())
        lines.append(f"Auto-trader: ARMED (paper){' | ' + lim if lim else ''}.")
    else:
        lines.append("Auto-trader: not armed.")
    if not entries:
        lines.append("Watchlist is empty. Add rules (`autotrader add ...`) or open journal trades.")
        return "\n".join(lines)
    for entry in entries:
        symbol = str(entry.get("symbol") or "?")
        if entry.get("error"):
            lines.append(f"• {symbol}: no quote ({entry['error']})")
            continue
        bits = [f"• {symbol} {float(entry['price']):g}"]
        change = entry.get("change_pct")
        if change is not None:
            bits.append(f"({float(change):+.1f}% vs open)")
        rule = entry.get("rule") or {}
        buy_dist = level_distance(entry["price"], rule.get("buy_below"))
        sell_dist = level_distance(entry["price"], rule.get("sell_above"))
        if buy_dist:
            bits.append(f"buy<{float(rule['buy_below']):g} [{buy_dist}]")
        if sell_dist:
            bits.append(f"sell>{float(rule['sell_above']):g} [{sell_dist}]")
        lines.append(" ".join(bits))
        for headline in (entry.get("news") or [])[:2]:
            lines.append(f"  – {headline}")
    lines.append("Schedule this daily: `schedule daily 08:45 premarket`.")
    return "\n".join(lines)
