"""Live market data (no key needed) + simple strategy backtests.

Crypto quotes/history come from Binance's public REST API; equities from
Stooq's free daily CSV. Backtests are simulations over fetched history —
they never place real orders (see broker.py for execution).
"""
from __future__ import annotations

import csv
import io
import re
import math
import time

import requests

_HEADERS = {"User-Agent": "Mozilla/5.0 (ZENO market data)"}
_TIMEOUT = 20


def _norm(symbol: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "", (symbol or "").upper())


def is_crypto(symbol: str) -> bool:
    s = _norm(symbol)
    if s in ("BTC", "ETH", "SOL", "DOGE", "XRP", "ADA", "BNB"):
        return True
    return s.endswith("USDT") and len(s) > 4


def _crypto_symbol(symbol: str) -> str:
    s = _norm(symbol)
    if s.endswith("USDT"):
        return s
    if s.endswith("USD"):
        return s[:-3] + "USDT"
    return s + "USDT"


_COINGECKO = {"BTC": "bitcoin", "ETH": "ethereum", "SOL": "solana", "DOGE": "dogecoin",
              "XRP": "ripple", "ADA": "cardano", "BNB": "binancecoin"}


def _base_asset(s: str) -> str:
    return s[:-4] if s.endswith("USDT") else s[:-3] if s.endswith("USD") else s


def fresh_price(quote, now=None):
    """Paper execution requires provider time. A local download time is not evidence of freshness."""
    try:
        stamp=float(quote["as_of"])
        price=float(quote["price"])
        age=(time.time() if now is None else now)-stamp
        if quote.get("ok") and 0<=age<=300 and math.isfinite(price) and price>0:
            return price
    except (ValueError,TypeError,KeyError,OverflowError):
        pass
    return None


def fetch_quote(symbol: str, *, timestamped=False) -> dict:
    """Latest price via Binance, then CoinGecko/Stooq fallbacks (crypto),
    or Stooq (equities). Never raises: failures return ok=False."""
    s = _norm(symbol)
    if not s:
        return {"ok": False, "detail": "symbol required"}
    if is_crypto(s):
        try:
            if timestamped:
                response=requests.get("https://api.binance.com/api/v3/trades",
                    params={"symbol":_crypto_symbol(s),"limit":1},headers=_HEADERS,timeout=_TIMEOUT)
                response.raise_for_status()
                trade=response.json()[0]
                return dict(ok=True,symbol=s,price=float(trade["price"]),as_of=float(trade["time"])/1000,source="binance")
            r = requests.get("https://api.binance.com/api/v3/ticker/price",
                             params={"symbol": _crypto_symbol(s)}, headers=_HEADERS, timeout=_TIMEOUT)
            r.raise_for_status()
            return {"ok": True, "symbol": s, "price": float(r.json()["price"]), "source": "binance"}
        except Exception:
            pass
        cg = _COINGECKO.get(_base_asset(s))
        if cg:
            try:
                r = requests.get("https://api.coingecko.com/api/v3/simple/price",
                                 params={"ids": cg, "vs_currencies": "usd","include_last_updated_at":"true"}, headers=_HEADERS, timeout=_TIMEOUT)
                r.raise_for_status()
                data=r.json()[cg]
                return {"ok": True, "symbol": s, "price": float(data["usd"]), "source": "coingecko","as_of":data.get("last_updated_at")}
            except Exception:
                pass
        try:
            r = requests.get("https://stooq.com/q/l/", params={"s": f"{_base_asset(s).lower()}usd", "f": "sd2t2ohlcv", "h": "", "e": "csv"},
                             headers=_HEADERS, timeout=_TIMEOUT)
            r.raise_for_status()
            rows = list(csv.DictReader(io.StringIO(r.text)))
            if rows and rows[0].get("Close"):
                return {"ok": True, "symbol": s, "price": float(rows[0]["Close"]), "source": "stooq"}
        except Exception:
            pass
        return {"ok": False, "detail": f"live quote unavailable for {symbol} (tried Binance, CoinGecko, Stooq)"}
    if timestamped:
        chart=_yahoo_chart(symbol,"1d")
        meta=(chart or {}).get("meta") or {}
        if str(meta.get("symbol","")).upper()!=symbol.upper():
            return {"ok":False,"detail":"No verified time-stamped price."}
        return dict(ok=True,symbol=s,price=meta.get("regularMarketPrice"),as_of=meta.get("regularMarketTime"),source="yahoo")
    ticker = s.lower() if "." in symbol else f"{s.lower()}.us"
    try:
        r = requests.get("https://stooq.com/q/l/", params={"s": ticker, "f": "sd2t2ohlcv", "h": "", "e": "csv"},
                         headers=_HEADERS, timeout=_TIMEOUT)
        r.raise_for_status()
        rows = list(csv.DictReader(io.StringIO(r.text)))
        if rows and rows[0].get("Close"):
            return {"ok": True, "symbol": s, "price": float(rows[0]["Close"]), "source": "stooq","date":rows[0].get("Date")}
    except Exception:
        pass
    chart = _yahoo_chart(s)
    if chart:
        price = (chart.get("meta") or {}).get("regularMarketPrice")
        if price is not None:
            return {"ok": True, "symbol": s, "price": float(price), "source": "yahoo"}
    return {"ok": False, "detail": f"live quote unavailable for {symbol} (tried Stooq, Yahoo)"}


def _yahoo_chart(symbol: str, range_: str = "6mo") -> dict | None:
    try:
        r = requests.get("https://query2.finance.yahoo.com/v8/finance/chart/" + (symbol or "").upper(),
                         params={"range": range_, "interval": "1d"}, headers=_HEADERS, timeout=_TIMEOUT)
        r.raise_for_status()
        result = ((r.json() or {}).get("chart") or {}).get("result") or []
        return result[0] if result else None
    except Exception:
        return None


def fetch_history(symbol: str, limit: int = 120) -> dict:
    """Daily closes: Binance klines (crypto) or Stooq CSV (equities)."""
    s = _norm(symbol)
    if not s:
        return {"ok": False, "detail": "symbol required"}
    limit = max(10, min(500, int(limit)))
    if is_crypto(s):
        try:
            r = requests.get("https://api.binance.com/api/v3/klines",
                             params={"symbol": _crypto_symbol(s), "interval": "1d", "limit": limit},
                             headers=_HEADERS, timeout=_TIMEOUT)
            r.raise_for_status()
            closes = [float(k[4]) for k in r.json()]
            return {"ok": True, "symbol": s, "closes": closes, "source": "binance"}
        except Exception:
            pass
        cg = _COINGECKO.get(_base_asset(s))
        if cg:
            try:
                r = requests.get(f"https://api.coingecko.com/api/v3/coins/{cg}/market_chart",
                                 params={"vs_currency": "usd", "days": str(limit)},
                                 headers=_HEADERS, timeout=_TIMEOUT)
                r.raise_for_status()
                prices = (r.json() or {}).get("prices") or []
                closes = [float(p[1]) for p in prices]
                if closes:
                    return {"ok": True, "symbol": s, "closes": closes[-limit:], "source": "coingecko"}
            except Exception:
                pass
        return {"ok": False, "detail": f"history unavailable for {symbol} (tried Binance, CoinGecko)"}
    ticker = s.lower() if "." in symbol else f"{s.lower()}.us"
    closes: list[float] = []
    try:
        r = requests.get("https://stooq.com/q/d/l/", params={"s": ticker, "i": "d"},
                         headers=_HEADERS, timeout=_TIMEOUT)
        r.raise_for_status()
        for row in csv.DictReader(io.StringIO(r.text)):
            try:
                closes.append(float(row["Close"]))
            except (KeyError, TypeError, ValueError):
                continue
    except Exception:
        closes = []
    if closes:
        return {"ok": True, "symbol": s, "closes": closes[-limit:], "source": "stooq"}
    chart = _yahoo_chart(s, range_="2y" if limit > 250 else "6mo")
    if chart:
        quotes = (((chart.get("indicators") or {}).get("quote") or [{}])[0] or {}).get("close") or []
        closes = [float(c) for c in quotes if c is not None]
        if closes:
            return {"ok": True, "symbol": s, "closes": closes[-limit:], "source": "yahoo"}
    return {"ok": False, "detail": f"history unavailable for {symbol} (tried Stooq, Yahoo)"}


def backtest(symbol: str, fast: int = 9, slow: int = 21) -> dict:
    """SMA-crossover backtest over fetched daily closes (simulation)."""
    fast, slow = max(2, int(fast)), max(3, int(slow))
    if slow <= fast:
        return {"ok": False, "detail": "slow window must exceed fast window"}
    hist = fetch_history(symbol, limit=max(200, slow * 4))
    if not hist.get("ok") or len(hist["closes"]) <= slow:
        return {"ok": False, "detail": hist.get("detail") or f"not enough history for {symbol}"}
    closes = hist["closes"]

    def sma(i, n):
        return sum(closes[i - n + 1:i + 1]) / n

    cash, qty, trades = 10000.0, 0.0, 0
    for i in range(slow, len(closes)):
        if sma(i, fast) > sma(i, slow) and qty == 0:
            qty, cash, trades = cash / closes[i], 0.0, trades + 1
        elif sma(i, fast) < sma(i, slow) and qty > 0:
            cash, qty, trades = qty * closes[i], 0.0, trades + 1
    equity = cash + qty * closes[-1]
    return {"ok": True, "symbol": hist["symbol"], "source": hist["source"],
            "bars": len(closes), "trades": trades,
            "start_equity": 10000.0, "final_equity": round(equity, 2),
            "return_pct": round((equity / 10000.0 - 1) * 100, 2),
            "note": "Simulation over fetched daily closes; past performance says nothing about future results."}
