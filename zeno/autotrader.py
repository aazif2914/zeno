"""Supervised paper auto-trader: user rules + hard guardrails, never blind.

The middle path between "manual only" and reckless full automation:
- The trader only ever calls the injected place_order callable, which in
  Zeno is broker.place_order — paper-only enforced there (live configs are
  rejected before any request).
- Arming requires a Brain approval (autotrader_arm); disarming is instant
  and local. A daily-loss kill switch disarms automatically.
- Rules are explicit price thresholds the user wrote; every execution is
  logged through the injected log_trade and audited in the decision list.
- Quotes here are whatever the caller supplies (delayed free feeds in
  v1) — decisions carry the reason and price used, so journals stay
  honest about the data behind each order.
"""
from __future__ import annotations

import math
import time


def _finite(value, label: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{label} must be a number")
    if not math.isfinite(number):
        raise ValueError(f"{label} must be finite")
    return number


class AutoTrader:
    def __init__(self, *, place_order, log_trade=None, clock=time.time):
        self.place_order = place_order
        self.log_trade = log_trade
        self.clock = clock
        self.armed = False
        self.locked = False
        self.lock_reason = ""
        self.limits: dict = {}
        self.last_by_symbol: dict[str, float] = {}
        self.day_key: str | None = None

    def lock(self, reason: str = "") -> dict:
        self.locked = True
        self.armed = False
        self.lock_reason = str(reason)[:200]
        return {"ok": True, "locked": True, "armed": False,
                "detail": f"Auto-trader locked. {self.lock_reason}".strip()}

    def unlock(self) -> dict:
        self.locked = False
        self.lock_reason = ""
        return {"ok": True, "locked": False, "detail": "Auto-trader unlocked."}

    def arm(self, limits: dict | None = None) -> dict:
        if self.locked:
            raise ValueError("Auto-trader is locked after a loss streak. "
                             "Unlock it explicitly first (`autotrader unlock`).")
        limits = dict(limits or {})
        max_daily_loss = _finite(limits.get("max_daily_loss", 200.0), "max_daily_loss")
        if max_daily_loss <= 0:
            raise ValueError("max_daily_loss must be positive")
        max_positions = limits.get("max_positions", 3)
        if isinstance(max_positions, bool) or int(max_positions) != max_positions \
                or not 1 <= int(max_positions) <= 20:
            raise ValueError("max_positions must be an integer between 1 and 20")
        cooldown = _finite(limits.get("cooldown_s", 300), "cooldown_s")
        if cooldown < 0:
            raise ValueError("cooldown_s must not be negative")
        self.limits = {"max_daily_loss": max_daily_loss,
                       "max_positions": int(max_positions),
                       "cooldown_s": cooldown}
        self.armed = True
        self.day_key = None
        return {"ok": True, "armed": True, "limits": dict(self.limits)}

    def disarm(self) -> dict:
        self.armed = False
        return {"ok": True, "armed": False}

    def status(self) -> dict:
        return {"armed": self.armed, "limits": dict(self.limits)}

    @staticmethod
    def evaluate(rule: dict, close: float) -> dict:
        symbol = str(rule.get("symbol") or "").upper()
        if not symbol:
            return {"signal": "hold", "reason": "rule has no symbol"}
        try:
            price = float(close)
        except (TypeError, ValueError):
            return {"signal": "hold", "reason": "no usable quote"}
        buy_below = rule.get("buy_below")
        sell_above = rule.get("sell_above")
        if buy_below is not None and price <= float(buy_below):
            return {"signal": "buy", "reason": f"{symbol} at {price} <= buy threshold {buy_below}"}
        if sell_above is not None and price >= float(sell_above):
            return {"signal": "sell", "reason": f"{symbol} at {price} >= sell threshold {sell_above}"}
        return {"signal": "hold", "reason": f"{symbol} at {price} inside thresholds"}

    def tick(self, rules, quotes: dict, *, open_positions: int = 0,
             todays_pnl: float = 0.0, loss_streak: int = 0) -> dict:
        if int(loss_streak) >= 3:
            self.lock(f"{int(loss_streak)} losses in a row.")
            return {"ok": True, "armed": False, "locked": True, "decisions": [],
                    "detail": "Loss streak lock: auto-trader disarmed. "
                              "Unlock explicitly to continue."}
        if self.locked:
            return {"ok": True, "armed": False, "locked": True, "decisions": [],
                    "detail": f"Auto-trader is locked. {self.lock_reason}".strip()}
        if not self.armed:
            return {"ok": True, "armed": False, "decisions": [],
                    "detail": "Auto-trader is not armed. Arm it with approval first."}
        today = time.strftime("%Y-%m-%d", time.localtime(self.clock()))
        if self.day_key != today:
            self.day_key = today
        decisions: list[dict] = []
        max_daily_loss = float(self.limits.get("max_daily_loss", 200.0))
        max_positions = int(self.limits.get("max_positions", 3))
        cooldown = float(self.limits.get("cooldown_s", 300))

        if todays_pnl <= -max_daily_loss:
            self.armed = False
            return {"ok": True, "armed": False, "decisions": decisions,
                    "detail": (f"Daily loss limit reached ({todays_pnl:.2f} <= "
                               f"-{max_daily_loss:.2f}); auto-trader disarmed.")}

        for rule in rules or []:
            if not isinstance(rule, dict):
                continue
            symbol = str(rule.get("symbol") or "").upper()
            if not symbol:
                continue
            close = (quotes or {}).get(symbol)
            verdict = self.evaluate(rule, close) if close is not None else \
                {"signal": "hold", "reason": "no quote this tick"}
            decision = {"symbol": symbol, "signal": verdict["signal"],
                        "reason": verdict["reason"], "price": close}
            if verdict["signal"] == "hold":
                decisions.append({**decision, "action": "skip"})
                continue
            if verdict["signal"] == "buy" and open_positions >= max_positions:
                decisions.append({**decision, "action": "blocked",
                                  "detail": "max open positions reached"})
                continue
            last = self.last_by_symbol.get(symbol, 0.0)
            if self.clock() - last < cooldown:
                decisions.append({**decision, "action": "skip",
                                  "detail": "cooldown active"})
                continue
            try:
                qty = _finite(rule.get("qty", 1), "qty")
            except ValueError as error:
                decisions.append({**decision, "action": "blocked", "detail": str(error)})
                continue
            if qty <= 0:
                decisions.append({**decision, "action": "blocked",
                                  "detail": "qty must be positive"})
                continue
            side = verdict["signal"]
            try:
                result = self.place_order(symbol, qty, side)
            except Exception as error:  # noqa: BLE001
                decisions.append({**decision, "action": "failed", "detail": str(error)[:200]})
                continue
            self.last_by_symbol[symbol] = self.clock()
            if side == "buy":
                open_positions += 1
            executed = {"symbol": symbol, "side": side, "qty": qty,
                        "price": close, "stop": rule.get("stop"),
                        "reason": verdict["reason"]}
            if self.log_trade is not None:
                try:
                    self.log_trade(executed)
                except Exception:
                    pass
            decisions.append({**decision, "action": "executed",
                              "detail": str((result or {}).get("status") or "paper order placed")[:120]})
        return {"ok": True, "armed": self.armed, "decisions": decisions,
                "detail": f"{len(decisions)} rule(s) evaluated."}


def ensure_state(brain) -> "AutoTrader":
    """Return the brain's AutoTrader, creating it (disarmed) if needed."""
    state = getattr(brain, "_autotrader_state", None)
    if state is not None:
        return state
    from .broker import place_order as _paper_place_order

    def _log_trade(decision):
        price = float(decision.get("price") or 0)
        stop = decision.get("stop")
        stop = float(stop) if stop else (
            price * 0.95 if decision["side"] == "buy" else price * 1.05)
        brain.suite.journal_log(
            decision["symbol"], decision["side"], price, stop,
            float(decision["qty"]),
            notes=f"autotrader: {decision.get('reason', '')}"[:120])

    state = AutoTrader(place_order=_paper_place_order, log_trade=_log_trade)
    brain._autotrader_state = state
    return state
