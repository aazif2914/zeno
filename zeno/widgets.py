"""Live widgets: stock, crypto, ISS position, and a quick speed test.

All fetchers degrade gracefully offline (ok=False with a plain detail).
Network access uses only the standard library so widgets work anywhere
Zeno's core runs; responses are size-capped.
"""
from __future__ import annotations

import csv
import io
import json
import re
import time
import urllib.request

_UA = {"User-Agent": "ZenoWidgets/1.0"}
_SYMBOL_RE = re.compile(r"^[A-Za-z0-9.\-]{1,12}$")
_COIN_IDS = {"btc": "bitcoin", "bitcoin": "bitcoin", "eth": "ethereum",
             "ethereum": "ethereum", "sol": "solana", "solana": "solana",
             "doge": "dogecoin", "dogecoin": "dogecoin", "ada": "cardano",
             "cardano": "cardano", "xrp": "ripple", "ripple": "ripple"}


def _fetch(url: str, timeout: float = 10.0, cap: int = 262144) -> bytes:
    req = urllib.request.Request(url, headers=_UA)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read(cap + 1)


def stock(symbol: str) -> dict:
    sym = str(symbol or "").strip().upper()
    if not _SYMBOL_RE.match(sym):
        return {"ok": False, "detail": "Give a ticker like `widget stock AAPL`."}
    lookup = sym if ("." in sym or sym.isdigit()) else f"{sym.lower()}.us"
    try:
        raw = _fetch(f"https://stooq.com/q/l/?s={lookup}&f=sd2t2ohlcv&h&e=csv",
                     timeout=10, cap=8192).decode("utf-8", "replace")
        rows = list(csv.DictReader(io.StringIO(raw)))
        row = rows[0] if rows else {}
        close = row.get("Close") or ""
        if not close or close == "N/D":
            return {"ok": False, "detail": f"No quote for {sym} right now."}
        text = (f"{sym}: close {close} (open {row.get('Open', '?')}, "
                f"high {row.get('High', '?')}, low {row.get('Low', '?')}) on {row.get('Date', '?')}")
        return {"ok": True, "text": text, "data": dict(row)}
    except Exception as error:  # noqa: BLE001
        return {"ok": False, "detail": f"Stock lookup failed: {str(error)[:160]}"}


def crypto(coin: str = "bitcoin") -> dict:
    name = str(coin or "bitcoin").strip().lower()
    coin_id = _COIN_IDS.get(name) or (name if re.fullmatch(r"[a-z0-9\-]{2,32}", name) else None)
    if not coin_id:
        return {"ok": False, "detail": "Give a coin like `widget crypto ethereum`."}
    try:
        raw = _fetch("https://api.coingecko.com/api/v3/simple/price"
                     f"?ids={coin_id}&vs_currencies=usd&include_24hr_change=true",
                     timeout=10, cap=8192)
        data = json.loads(raw.decode("utf-8", "replace"))
        entry = data.get(coin_id) or {}
        price = entry.get("usd")
        if price is None:
            return {"ok": False, "detail": f"No price for {coin_id} right now."}
        change = entry.get("usd_24h_change")
        suffix = f", {float(change):+.1f}% (24h)" if isinstance(change, (int, float)) else ""
        return {"ok": True, "text": f"{coin_id}: ${float(price):,.2f}{suffix}",
                "data": entry}
    except Exception as error:  # noqa: BLE001
        return {"ok": False, "detail": f"Crypto lookup failed: {str(error)[:160]}"}


def iss() -> dict:
    try:
        raw = _fetch("http://api.open-notify.org/iss-now.json", timeout=10, cap=8192)
        data = json.loads(raw.decode("utf-8", "replace"))
        pos = data.get("iss_position") or {}
        lat, lon = float(pos["latitude"]), float(pos["longitude"])
        return {"ok": True,
                "text": f"ISS now over lat {lat:.2f}, lon {lon:.2f}.",
                "data": {"latitude": lat, "longitude": lon}}
    except Exception as error:  # noqa: BLE001
        return {"ok": False, "detail": f"ISS lookup failed: {str(error)[:160]}"}


def speedtest() -> dict:
    url = "https://speed.cloudflare.com/__down?bytes=1000000"
    try:
        req = urllib.request.Request(url, headers=_UA)
        start = time.monotonic()
        total = 0
        with urllib.request.urlopen(req, timeout=20) as resp:
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                total += len(chunk)
                if total >= 1_000_000:
                    break
        elapsed = max(time.monotonic() - start, 0.001)
        mbps = total * 8 / elapsed / 1_000_000
        return {"ok": True, "text": f"Download ~{mbps:.1f} Mbps ({total / 1e6:.2f} MB in {elapsed:.1f}s).",
                "data": {"mbps": round(mbps, 1), "bytes": total}}
    except Exception as error:  # noqa: BLE001
        return {"ok": False, "detail": f"Speed test failed: {str(error)[:160]}"}


_WEATHER_CODES = {
    0: "clear sky", 1: "mainly clear", 2: "partly cloudy", 3: "overcast",
    45: "fog", 48: "fog", 51: "light drizzle", 53: "drizzle", 55: "dense drizzle",
    61: "light rain", 63: "rain", 65: "heavy rain", 71: "light snow",
    73: "snow", 75: "heavy snow", 80: "rain showers", 81: "rain showers",
    82: "violent rain showers", 95: "thunderstorm", 96: "thunderstorm with hail",
    99: "thunderstorm with hail",
}


def weather(city: str = "") -> dict:
    name = " ".join(str(city or "").split())
    if not name:
        return {"ok": False, "detail": "Give a city like `widget weather Kochi`."}
    try:
        from urllib.parse import quote_plus
        geo = json.loads(_fetch(
            f"https://geocoding-api.open-meteo.com/v1/search?name={quote_plus(name)}"
            "&count=1&language=en&format=json", timeout=10, cap=65536).decode("utf-8", "replace"))
        results = geo.get("results") or []
        if not results:
            return {"ok": False, "detail": f"City not found: {name}"}
        place = results[0]
        lat, lon = place["latitude"], place["longitude"]
        fc = json.loads(_fetch(
            f"https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}"
            "&current=temperature_2m,weather_code,wind_speed_10m",
            timeout=10, cap=65536).decode("utf-8", "replace"))
        cur = fc.get("current") or {}
        code = cur.get("weather_code")
        label = _WEATHER_CODES.get(code, f"code {code}")
        place_name = ", ".join(str(x) for x in (place.get("name"), place.get("country")) if x)
        return {"ok": True,
                "text": f"{place_name}: {cur.get('temperature_2m')}°C, {label}, "
                        f"wind {cur.get('wind_speed_10m')} km/h.",
                "data": {"place": place_name, "current": cur}}
    except Exception as error:  # noqa: BLE001
        return {"ok": False, "detail": f"Weather lookup failed: {str(error)[:160]}"}


def _rss_headlines(raw: bytes, limit: int = 5) -> list[str]:
    import xml.etree.ElementTree as ET
    root = ET.fromstring(raw)
    out = []
    for item in root.findall(".//item")[:limit]:
        title = (item.findtext("title") or "").strip()
        if title:
            out.append(title)
    return out


_PRICE_RE = re.compile(r"[$₹£€]\s?[\d,]+(?:\.\d{2})?")


def _parse_shopping_html(html: str, limit: int = 5) -> list[dict]:
    """Parse DuckDuckGo HTML results into {title, price, url} (best-effort)."""
    from urllib.parse import parse_qs, unquote, urlparse

    results = []
    for m in re.finditer(
            r'class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>'
            r'(?:(?!</a>).)*?class="result__snippet"[^>]*>(.*?)</a>',
            html or "", re.DOTALL):
        href, title_html, snippet_html = m.group(1), m.group(2), m.group(3)
        query = parse_qs(urlparse(href).query)
        link = unquote(query.get("uddg", [""])[0] or href)
        strip = lambda s: re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", s)).strip()
        title, snippet = strip(title_html), strip(snippet_html)
        price_match = _PRICE_RE.search(snippet)
        results.append({"title": title,
                        "price": price_match.group(0) if price_match else None,
                        "url": link})
        if len(results) >= limit:
            break
    return results


def shopping(query: str = "") -> dict:
    q = " ".join(str(query or "").split())
    if not q:
        return {"ok": False, "detail": "Give a product like `widget shopping headphones`."}
    try:
        from urllib.parse import quote_plus
        raw = _fetch(f"https://html.duckduckgo.com/html/?q={quote_plus(q + ' buy price')}",
                     timeout=15, cap=262144).decode("utf-8", "replace")
        items = _parse_shopping_html(raw)
        if not items:
            return {"ok": False, "detail": f"No shopping results for {q!r} right now."}
        lines = [f"{i['title']}" + (f" — {i['price']}" if i.get("price") else "")
                 for i in items]
        return {"ok": True, "text": "Shopping: " + " | ".join(lines), "data": {"items": items}}
    except Exception as error:  # noqa: BLE001
        return {"ok": False, "detail": f"Shopping search failed: {str(error)[:160]}"}


def cricket() -> dict:
    try:
        raw = _fetch("https://www.espn.com/espn/rss/cricket/news", timeout=10, cap=262144)
        headlines = _rss_headlines(raw, limit=5)
        if not headlines:
            return {"ok": False, "detail": "No cricket headlines right now."}
        return {"ok": True, "text": "Cricket headlines: " + " | ".join(headlines),
                "data": {"headlines": headlines}}
    except Exception as error:  # noqa: BLE001
        return {"ok": False, "detail": f"Cricket headlines failed: {str(error)[:160]}"}


def _study_state_path(state_path=None):
    if state_path is not None:
        return state_path
    from .config import DATA_DIR
    return DATA_DIR / "study-session.json"


def start_study_session(minutes: int, state_path=None) -> dict:
    import json as _json
    import time as _time

    try:
        mins = int(minutes)
    except (TypeError, ValueError):
        return {"ok": False, "detail": "minutes must be a number like `study guard start 25`."}
    if not 1 <= mins <= 480:
        return {"ok": False, "detail": "study session must be 1-480 minutes."}
    path = _study_state_path(state_path)
    started = _time.time()
    state = {"started_at": started, "ends_at": started + mins * 60, "minutes": mins}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_json.dumps(state), encoding="utf-8")
    return {"ok": True, "text": f"Study session started: {mins} minutes of focus.",
            "data": state}


def study_status(state_path=None, process_names=None) -> dict:
    import json as _json
    import time as _time

    path = _study_state_path(state_path)
    try:
        state = _json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"ok": True, "text": "No active study session. Start one with `study guard start 25`.",
                "data": {"active": False}}
    remaining = int(state.get("ends_at", 0) - _time.time())
    if remaining <= 0:
        path.unlink(missing_ok=True)
        return {"ok": True, "text": "Study session finished — nice work.", "data": {"active": False}}
    guard = study_guard(process_names)
    mins, secs = divmod(remaining, 60)
    return {"ok": True,
            "text": f"Study session: {mins}m {secs}s left. {guard['text']}",
            "data": {"active": True, "remaining_s": remaining,
                     "distracting": guard.get("data", {}).get("distracting", [])}}


def stop_study_session(state_path=None) -> dict:
    path = _study_state_path(state_path)
    existed = path.exists()
    path.unlink(missing_ok=True)
    return {"ok": True,
            "text": "Study session stopped." if existed else "No active study session.",
            "data": {"active": False}}


def news(topic: str = "") -> dict:
    query = " ".join(str(topic or "").split()) or "technology"
    try:
        from urllib.parse import quote_plus
        raw = _fetch("https://news.google.com/rss/search"
                     f"?q={quote_plus(query)}&hl=en-US&gl=US&ceid=US:en",
                     timeout=10, cap=262144)
        headlines = _rss_headlines(raw, limit=5)
        if not headlines:
            return {"ok": False, "detail": f"No headlines found for {query!r}."}
        return {"ok": True, "text": "Headlines: " + " | ".join(headlines),
                "data": {"headlines": headlines}}
    except Exception as error:  # noqa: BLE001
        return {"ok": False, "detail": f"News lookup failed: {str(error)[:160]}"}


_DISTRACTING = ("discord", "spotify", "steam", "valorant", "minecraft", "fortnite",
                "league of legends", "tiktok", "roblox", "genshin")
_GAMES = ("steam", "valorant", "minecraft", "fortnite", "league of legends",
          "dota", "cs2", "counter-strike", "genshin", "roblox", "apex legends")


def _running_process_names() -> list[str]:
    try:
        from .workstation import list_processes
        names = []
        for proc in list_processes(limit=300) or []:
            if isinstance(proc, dict):
                name = str(proc.get("name") or proc.get("exe") or "")
            else:
                name = str(proc)
            if name:
                names.append(name)
        return names
    except Exception:
        return []


def _matching(names, needles) -> list[str]:
    lowered = [n.lower() for n in names]
    return [n for n, low in zip(names, lowered)
            if any(needle in low for needle in needles)]


def study_guard(process_names=None) -> dict:
    names = list(process_names) if process_names is not None else _running_process_names()
    distracting = _matching(names, _DISTRACTING)
    if distracting:
        return {"ok": True,
                "text": f"Study guard: distracting apps running — {', '.join(sorted(set(distracting)))}. "
                        "Close them to stay focused.",
                "data": {"distracting": distracting}}
    return {"ok": True, "text": "Study guard: all clear, no distracting apps running.",
            "data": {"distracting": []}}


def game_sentinel(process_names=None) -> dict:
    names = list(process_names) if process_names is not None else _running_process_names()
    games = _matching(names, _GAMES)
    if games:
        return {"ok": True,
                "text": f"Game sentinel: gaming right now — {', '.join(sorted(set(games)))}. "
                        "Zeno will keep quiet unless you call it.",
                "data": {"games": games}}
    return {"ok": True, "text": "Game sentinel: no games running.", "data": {"games": []}}


def _kelly_widget(arg: str) -> dict:
    from .trader_tools import kelly_from_spec
    return kelly_from_spec(arg)


def _invoice_widget(arg: str) -> dict:
    from .config import DATA_DIR
    from .entrepreneur_tools import invoice_from_spec
    return invoice_from_spec(arg, DATA_DIR / "invoices")


def widget(kind: str, arg: str = "") -> dict:
    routes = {
        "stock": lambda: stock(arg),
        "crypto": lambda: crypto(arg or "bitcoin"),
        "iss": iss,
        "speed": speedtest,
        "speedtest": speedtest,
        "weather": lambda: weather(arg),
        "news": lambda: news(arg),
        "shopping": lambda: shopping(arg),
        "cricket": cricket,
        "study": study_guard,
        "game": game_sentinel,
        "kelly": lambda: _kelly_widget(arg),
        "invoice": lambda: _invoice_widget(arg),
    }
    fn = routes.get(str(kind or "").strip().lower())
    if fn is None:
        return {"ok": False,
                "detail": "Widgets: `widget stock AAPL`, `widget crypto bitcoin`, `widget iss`, "
                           "`widget speed`, `widget weather Kochi`, `widget news AI`, `widget shopping headphones`, "
                           "`widget cricket`, `widget study`, `widget game`."}
    return fn()
