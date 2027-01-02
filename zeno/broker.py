"""Paper-only order execution via Alpaca REST.

Credentials come from the `broker` block in config/config.json
({"api_key_id": ..., "api_secret_key": ..., "paper": true}) or the
ALPACA_API_KEY_ID / ALPACA_API_SECRET_KEY environment variables. Without
credentials there is no execution: callers fall back to the paper simulator
and say so. A legacy live configuration is rejected before any request.
"""
from __future__ import annotations

import os
from math import isfinite

import requests

from .config import load_settings

_HEADERS_BASE = {"Content-Type": "application/json"}
_PAPER_URL = "https://paper-api.alpaca.markets"
_PAPER_REQUIRED = "Zeno supports paper trading only. Connect an Alpaca paper account."


def _cfg() -> dict:
    cfg = load_settings().get("broker") or {}
    return {
        "key": cfg.get("api_key_id") or os.environ.get("ALPACA_API_KEY_ID") or "",
        "secret": cfg.get("api_secret_key") or os.environ.get("ALPACA_API_SECRET_KEY") or "",
        "paper": cfg.get("paper", True),
    }


def broker_status() -> dict:
    cfg = _cfg()
    return {"configured": bool(cfg["key"] and cfg["secret"]),
            "paper": True, "environment": "paper", "blocked": cfg["paper"] is not True}


def test_broker_connection() -> dict:
    cfg = _cfg()
    if cfg["paper"] is not True:
        return {"ok": False, "detail": _PAPER_REQUIRED}
    if not cfg["key"] or not cfg["secret"]:
        return {"ok": False, "detail": "Needs setup · add Alpaca credentials."}
    try:
        response = requests.get(f"{_PAPER_URL}/v2/account", timeout=8, allow_redirects=False,
                                headers={"APCA-API-KEY-ID": cfg["key"],
                                         "APCA-API-SECRET-KEY": cfg["secret"]})
        if response.status_code == 200 and response.json().get("id"):
            return {"ok": True, "detail": "Paper account is readable."}
        return {"ok": False, "detail": f"Unverified · Alpaca returned HTTP {response.status_code}."}
    except (requests.RequestException, ValueError, AttributeError):
        return {"ok": False, "detail": "Unverified · unable to read the Alpaca account."}


def read_paper(resource: str):
    cfg = _cfg()
    if (resource not in ("account", "positions") or cfg["paper"] is not True
            or not cfg["key"] or not cfg["secret"]):
        raise ValueError("A paper account is required.")
    response = requests.get(f"{_PAPER_URL}/v2/{resource}", timeout=8, allow_redirects=False,
                            headers={"APCA-API-KEY-ID": cfg["key"], "APCA-API-SECRET-KEY": cfg["secret"]})
    data = response.json() if response.status_code == 200 else None
    if (resource == "account" and isinstance(data, dict) and data.get("id")) or (
            resource == "positions" and isinstance(data, list)):
        return data
    raise ValueError("Couldn't verify the paper result.")


def place_order(symbol: str, qty: float, side: str) -> dict:
    cfg = _cfg()
    if cfg["paper"] is not True:
        return {"ok": False, "detail": _PAPER_REQUIRED}
    if not (cfg["key"] and cfg["secret"]):
        return {"ok": False, "detail": "broker not configured (set broker keys in config/config.json "
                                       "or ALPACA_API_KEY_ID/ALPACA_API_SECRET_KEY)"}
    side = (side or "").lower()
    if side not in ("buy", "sell"):
        return {"ok": False, "detail": f"side must be buy or sell, got {side!r}"}
    try:
        qty = float(qty)
    except (TypeError, ValueError):
        return {"ok": False, "detail": "quantity must be a number"}
    if not isfinite(qty) or qty <= 0:
        return {"ok": False, "detail": "quantity must be positive"}
    headers = {**_HEADERS_BASE, "APCA-API-KEY-ID": cfg["key"],
               "APCA-API-SECRET-KEY": cfg["secret"]}
    payload = {"symbol": (symbol or "").upper(), "qty": str(qty), "side": side,
               "type": "market", "time_in_force": "day"}
    r = requests.post(f"{_PAPER_URL}/v2/orders", json=payload, headers=headers, timeout=30,
                      allow_redirects=False)
    if not 200 <= r.status_code < 300:
        return {"ok": False, "detail": f"Paper broker returned HTTP {r.status_code}."}
    order = r.json()
    return {"ok": True, "environment": "paper",
            "order_id": order.get("id"), "status": order.get("status"),
            "symbol": order.get("symbol"), "side": order.get("side"), "qty": order.get("qty")}
