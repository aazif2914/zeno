"""Company mode: WooCommerce (read-first), profit math, competitor
watch, product scouting, grounded listing drafts. Writes to a store are
approval-gated and drafts-only by default.
"""
from __future__ import annotations

import json
import re
from math import isfinite

import requests

from .config import load_settings

HEADERS = {"User-Agent": "Mozilla/5.0 (ZENO company mode)"}


def profit(cost: float, price: float, fees: float = 0.0, shipping: float = 0.0) -> dict:
    if not all(isfinite(value) and value >= 0 for value in (cost, price, fees, shipping)):
        raise ValueError("Enter finite, nonnegative amounts for price, cost, fees and shipping.")
    margin = price - cost - fees - shipping
    pct = (margin / price * 100) if price else 0.0
    markup = (margin / cost * 100) if cost else 0.0
    breakeven = cost + fees + shipping
    if not all(map(isfinite, (margin, pct, markup, breakeven))):
        raise ValueError("The calculated margin exceeds the supported range.")
    return {"cost": cost, "price": price, "fees": fees, "shipping": shipping,
            "margin": round(margin, 2), "margin_pct": round(pct, 1),
            "markup_pct": round(markup, 1), "breakeven_price": round(breakeven, 2)}


def _store_cfg() -> dict:
    cfg = load_settings()
    store = cfg.get("store")
    return store if isinstance(store, dict) else {}


def store_connection() -> dict:
    store = _store_cfg()
    return {"configured": all(isinstance(store.get(key), str) and store[key].strip()
                              for key in ("site_url", "consumer_key", "consumer_secret"))}


def test_store_connection() -> dict:
    if not store_connection()["configured"]:
        return {"ok": False, "detail": "Needs setup · add WooCommerce credentials."}
    try:
        products = woo_request("products?per_page=1")
        if isinstance(products, list):
            return {"ok": True, "detail": "WooCommerce product access verified."}
    except (requests.RequestException, ValueError, RuntimeError):
        pass
    return {"ok": False, "detail": "Unverified · WooCommerce product access failed."}


def woo_request(path: str, method: str = "GET", payload: dict | None = None, *, config=None) -> dict | list:
    store = _store_cfg() if config is None else config
    site = (store.get("site_url") or "").rstrip("/")
    ck, cs = store.get("consumer_key") or "", store.get("consumer_secret") or ""
    if not site or not ck or not cs:
        raise RuntimeError("WooCommerce not configured: set store.site_url/consumer_key/"
                           "consumer_secret in config/config.json")
    url = f"{site}/wp-json/wc/v3/{path.lstrip('/')}"
    r = requests.request(method, url, auth=(ck, cs), json=payload, timeout=30, allow_redirects=False)
    if not 200 <= r.status_code < 300:
        raise RuntimeError(f"WooCommerce returned HTTP {r.status_code}.")
    return r.json()


def store_status() -> dict:
    orders = woo_request("orders?per_page=10&status=processing")
    unavailable = woo_request("products?per_page=20&stock_status=outofstock")
    if not isinstance(orders, list) or not isinstance(unavailable, list) or not all(
        isinstance(row, dict) for row in [*orders, *unavailable]
    ):
        raise ValueError("WooCommerce returned an unexpected response.")
    return {"open_orders": len(orders), "out_of_stock": len(unavailable), "orders": orders}


def _extract_price(html: str) -> float | None:
    """Best-effort price extraction: JSON-LD, meta tags, microdata, then a
    currency-marked amount near price-ish context."""
    patterns = [
        r'"price"\s*:\s*"?([\d,]+\.\d{2})"?',
        r'property="product:price:amount"[^>]*content="([\d.,]+)"',
        r'content="([\d.,]+)"[^>]*property="product:price:amount"',
        r'itemprop="price"[^>]*content="([\d.,]+)"',
    ]
    for pat in patterns:
        m = re.search(pat, html, re.S | re.I)
        if m:
            try:
                return float(m.group(1).replace(",", ""))
            except ValueError:
                continue
    m = re.search(r'(?:price|₹|rs\.?|\$|€|£)\s*[:\-]?\s*(\d{1,3}(?:,\d{3})*(?:\.\d{2})?|\d+(?:\.\d{2})?)', html, re.I)
    if m:
        try:
            value = float(m.group(1).replace(",", ""))
            return value if value > 0 else None
        except ValueError:
            return None
    return None


def competitor_price(url: str) -> dict:
    """Extract a visible price from a competitor product page (SSRF-safe)."""
    from .security_shield import is_safe_public_url

    safe, reason = is_safe_public_url(url)
    if not safe:
        raise RuntimeError(reason)
    r = requests.get(url, headers=HEADERS, timeout=25)
    html = r.text or ""
    price = _extract_price(html)
    t = re.search(r'<meta property="og:title" content="(.*?)"', html, re.S)
    title = t.group(1)[:200] if t else ""
    if price is None:
        raise RuntimeError("no machine-readable price found on that page")
    return {"url": url, "title": title, "price": price}


def check_price_drop(url: str, target_price: float) -> dict:
    """Check whether a public product URL is at or below ``target_price``."""
    try:
        info = competitor_price(url)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "url": url, "target_price": float(target_price), "detail": str(exc)[:200]}
    current = float(info["price"])
    target = float(target_price)
    dropped = current <= target
    return {
        "ok": True,
        "dropped": dropped,
        "url": url,
        "title": info.get("title", ""),
        "price": current,
        "target_price": target,
        "diff": round(current - target, 2),
        "detail": (
            f"Price drop hit! {current:.2f} <= target {target:.2f}"
            if dropped
            else f"Current {current:.2f} is still above target {target:.2f}"
        ),
    }


def scout(query: str, limit: int = 8) -> list[dict]:
    """Search public results, falling back when the HTML endpoint is unavailable."""
    try:
        response = requests.get("https://html.duckduckgo.com/html/",
                                params={"q": query}, headers=HEADERS, timeout=8)
        response.raise_for_status()
        html = response.text if response.status_code == 200 else ""
    except requests.RequestException:
        html = ""
    results = []
    snippets = [re.sub(r"<[^>]+>", "", m.group(1)).strip()
                for m in re.finditer(r'class="result__snippet"[^>]*>(.*?)</a>', html, re.S)]
    for i, m in enumerate(re.finditer(r'class="result__a" href="([^"]+)">(.*?)</a>', html, re.S)):
        href = re.sub(r".*uddg=([^&]+).*", r"\1", m.group(1))
        from urllib.parse import unquote
        title = re.sub(r"<[^>]+>", "", m.group(2)).strip()
        snippet = snippets[i] if i < len(snippets) else ""
        results.append({"title": title, "url": unquote(href), "snippet": snippet})
        if len(results) >= limit:
            break
    if results:
        return results

    from xml.etree import ElementTree

    response = requests.get("https://www.bing.com/search",
                            params={"q": query, "format": "rss"}, headers=HEADERS, timeout=10)
    response.raise_for_status()
    try:
        feed = ElementTree.fromstring(response.content)
    except ElementTree.ParseError:
        return []
    return [{"title": item.findtext("title", ""),
             "url": item.findtext("link", ""),
             "snippet": re.sub(r"<[^>]+>", "", item.findtext("description", ""))}
            for item in feed.findall("./channel/item")[:limit]]


def make_listing(title: str, facts: list[str], price: float | None = None) -> dict:
    """Grounded listing draft: only claims present in `facts` are used."""
    body_facts = [f.strip() for f in facts if f and f.strip()]
    desc = " ".join(body_facts) or f"{title} — details coming from Boss."
    payload = {"name": title, "type": "simple", "status": "draft",
               "description": desc}
    if price is not None:
        payload["regular_price"] = f"{price:.2f}"
    return payload


def push_draft_listing(payload: dict) -> dict:
    """Create a DRAFT product. Caller must have an approved approval."""
    return woo_request("products", method="POST", payload=payload)


def payload_json(d: dict) -> str:
    return json.dumps(d)
