"""Trader upgrades on top of the suites trade journal.

Kelly position sizing (half-Kelly by default — full Kelly is too fragile
for real accounts) and R-multiple analytics over closed journal trades.
Pure functions over plain dicts so they work with suites.journal_list()
rows and with hand-built lists alike.
"""
from __future__ import annotations


def kelly_fraction(win_rate: float, avg_win: float, avg_loss: float) -> float:
    """Full-Kelly fraction f* = p - (1-p)/b, clamped to [0, 0.5]."""
    try:
        p = float(win_rate)
        w = abs(float(avg_win))
        l = abs(float(avg_loss))
    except (TypeError, ValueError):
        raise ValueError("win rate and average win/loss must be numbers")
    if not 0.0 <= p <= 1.0:
        raise ValueError("win rate must be between 0 and 1")
    if l <= 0:
        raise ValueError("average loss must be positive")
    b = w / l
    fraction = p - (1.0 - p) / b if b > 0 else 0.0
    return max(0.0, min(0.5, fraction))


def kelly_position_size(account: float, win_rate: float, avg_win: float,
                        avg_loss: float, entry: float, stop: float, *,
                        fraction: float = 0.5) -> dict:
    """Quantity sized by (fractional) Kelly risk over |entry-stop| distance."""
    try:
        acct = float(account)
        ent, stp = float(entry), float(stop)
        frac = float(fraction)
    except (TypeError, ValueError):
        raise ValueError("account, entry, stop and fraction must be numbers")
    if acct <= 0:
        raise ValueError("account must be positive")
    if not 0.0 < frac <= 1.0:
        raise ValueError("fraction must be in (0, 1]")
    risk_per_share = abs(ent - stp)
    if risk_per_share <= 0:
        raise ValueError("entry and stop must differ")
    kelly = kelly_fraction(win_rate, avg_win, avg_loss)
    risk_amount = acct * kelly * frac
    qty = risk_amount / risk_per_share if kelly > 0 else 0.0
    return {"qty": round(qty, 4), "kelly": round(kelly, 4),
            "risk_amount": round(risk_amount, 2),
            "risk_per_share": round(risk_per_share, 4)}


def kelly_from_spec(spec: str) -> dict:
    """Parse 'account winrate% avgwin avgloss entry stop' into a Kelly sizing answer."""
    parts = str(spec or "").split()
    if len(parts) != 6:
        return {"ok": False,
                "detail": "Usage: `widget kelly <account> <winrate%> <avgwin> <avgloss> <entry> <stop>` "
                          "e.g. `widget kelly 100000 60 200 100 50 48`."}
    try:
        account, winrate, avgwin, avgloss, entry, stop = (float(x) for x in parts)
    except ValueError:
        return {"ok": False, "detail": "Kelly inputs must be numbers: account winrate% avgwin avgloss entry stop."}
    try:
        size = kelly_position_size(account, winrate / 100.0 if winrate > 1 else winrate,
                                   avgwin, avgloss, entry, stop)
    except ValueError as error:
        return {"ok": False, "detail": str(error)}
    return {"ok": True,
            "text": (f"Kelly (half-Kelly): qty {size['qty']}, kelly {size['kelly'] * 100:.1f}%, "
                     f"risk ${size['risk_amount']:.0f} on ${account:,.0f} account "
                     f"({size['risk_per_share']}/share risk)."),
            "data": size}


def trade_r_multiples(trades) -> dict:
    """R multiples for closed trades: pnl / (|entry-stop| * qty)."""
    multiples = []
    for trade in trades or []:
        if not isinstance(trade, dict):
            continue
        try:
            pnl = trade.get("pnl")
            if pnl is None:
                continue
            risk = abs(float(trade["entry"]) - float(trade["stop"])) * abs(float(trade["qty"]))
            if risk <= 0:
                continue
            multiples.append(round(float(pnl) / risk, 3))
        except (KeyError, TypeError, ValueError):
            continue
    if not multiples:
        return {"ok": True, "count": 0, "avg_r": 0.0, "expectancy_r": 0.0,
                "win_rate": 0.0, "best": None, "worst": None, "multiples": []}
    wins = sum(1 for m in multiples if m > 0)
    return {"ok": True, "count": len(multiples),
            "avg_r": round(sum(multiples) / len(multiples), 3),
            "expectancy_r": round(sum(multiples) / len(multiples), 3),
            "win_rate": round(wins / len(multiples), 3),
            "best": max(multiples), "worst": min(multiples),
            "multiples": multiples}


def loss_streak(trades, *, lock_at: int = 3) -> dict:
    """Consecutive losses at the end of the closed-trade history (most recent first)."""
    closed = [t for t in trades or []
              if isinstance(t, dict) and t.get("status") == "closed" and t.get("pnl") is not None]
    closed.sort(key=lambda t: float(t.get("closed_at") or 0), reverse=True)
    streak = 0
    for trade in closed:
        try:
            pnl = float(trade["pnl"])
        except (TypeError, ValueError):
            break
        if pnl < 0:
            streak += 1
        else:
            break
    locked = streak >= max(1, int(lock_at))
    if locked:
        text = (f"{streak} losses in a row — revenge-trade territory. "
                "Auto-trader is locked; unlock only when you are sure.")
    elif streak:
        text = f"{streak} loss(es) in a row. Stay disciplined."
    else:
        text = "No loss streak."
    return {"streak": streak, "locked": locked, "text": text}


def open_risk(trades, capital: float, *, max_total_pct: float = 6.0,
              max_trade_pct: float = 2.0) -> dict:
    """Money at risk across open journal trades vs capital, with warnings."""
    try:
        cap = float(capital)
    except (TypeError, ValueError):
        raise ValueError("capital must be a number")
    if cap <= 0:
        raise ValueError("capital must be positive")
    positions = []
    for trade in trades or []:
        if not isinstance(trade, dict) or trade.get("status") != "open":
            continue
        try:
            entry = float(trade["entry"])
            stop = float(trade["stop"])
            qty = float(trade["qty"])
        except (KeyError, TypeError, ValueError):
            continue
        risk = abs(entry - stop) * qty
        if risk <= 0:
            continue
        positions.append({"id": trade.get("id"), "symbol": trade.get("symbol"),
                          "side": trade.get("side"), "risk": round(risk, 2),
                          "risk_pct": round(risk / cap * 100.0, 2)})
    total = round(sum(p["risk"] for p in positions), 2)
    total_pct = round(total / cap * 100.0, 2) if cap else 0.0
    warnings = []
    if total_pct > max_total_pct:
        warnings.append(f"Total open risk {total_pct:.1f}% exceeds the {max_total_pct:g}% cap.")
    for pos in positions:
        if pos["risk_pct"] > max_trade_pct:
            warnings.append(f"{pos['symbol']} risks {pos['risk_pct']:.1f}% on one trade "
                            f"(cap {max_trade_pct:g}%).")
    if not positions:
        text = "No open trades with entry/stop/qty yet — nothing at risk."
    else:
        lines = [f"Open risk: {total:,.2f} of {cap:,.0f} capital ({total_pct:.1f}%) "
                 f"across {len(positions)} position(s)."]
        lines += [f"• #{p['id']} {p['symbol']} {p['side']}: risk {p['risk']:,.2f} "
                  f"({p['risk_pct']:.1f}%)" for p in positions]
        lines += [f"⚠ {w}" for w in warnings]
        text = "\n".join(lines)
    return {"ok": True, "text": text, "total": total, "total_pct": total_pct,
            "positions": positions, "warnings": warnings}


def risk_report(trades) -> dict:
    stats = trade_r_multiples(trades)
    if not stats["count"]:
        return {"ok": True, "text": "No closed trades with a stop yet — log trades with entry/stop/qty to see R multiples.",
                "data": stats}
    text = (f"R analytics over {stats['count']} closed trade(s): "
            f"expectancy {stats['expectancy_r']:+.2f}R/trade, win rate "
            f"{stats['win_rate'] * 100:.0f}%, best {stats['best']:+.1f}R, worst {stats['worst']:+.1f}R.")
    return {"ok": True, "text": text, "data": stats}
