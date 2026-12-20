"""Utility micro-skills: free RSS news, offline dictionary, uptime check,
audio brief generator, and sanitized JSONL training export.
"""
from __future__ import annotations

import difflib
import json
import re
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import quote_plus
from xml.etree import ElementTree

import requests

from .config import DATA_DIR
from .security_shield import is_safe_public_url, strip_credentials

_HEADERS = {"User-Agent": "Mozilla/5.0 (Zeno Utility)"}

# Compact zero-dependency offline dictionary for Student & Business modes.
_OFFLINE_DICT: dict[str, str] = {
    "algorithm": "A step-by-step procedure for solving a problem or performing a calculation.",
    "amortization": "Spreading the cost of an asset or loan repayment across regular installments over time.",
    "arbitrage": "Buying an asset in one market and simultaneously selling it at a higher price in another.",
    "benchmark": "A standard reference point used to measure or compare performance.",
    "breakout": "In trading, price moving clearly above resistance or below support with momentum.",
    "cac": "Customer Acquisition Cost: total marketing and sales spend divided by new customers gained.",
    "catalyst": "Something that speeds up a chemical reaction, decision, or major market move.",
    "compound": "Interest or growth calculated on both the initial amount and accumulated previous gains.",
    "conversion": "The percentage of visitors or leads who complete a target action like buying or signing up.",
    "drawdown": "The peak-to-trough percentage decline in a trading account or investment.",
    "elasticity": "How strongly demand or supply responds to a change in price.",
    "entropy": "A measure of disorder or uncertainty in a physical or information system.",
    "equilibrium": "A balanced state where opposing forces or supply and demand cancel out.",
    "funnel": "The staged journey turning strangers into leads, buyers, and repeat customers.",
    "gross margin": "Revenue minus direct cost of goods sold, expressed as a percentage of revenue.",
    "hypothesis": "A testable proposed explanation made before running an experiment.",
    "inertia": "The tendency of an object to keep its state of motion unless acted on by a force.",
    "kpi": "Key Performance Indicator: a measurable metric showing progress toward an objective.",
    "leverage": "Using borrowed capital or reusable systems to amplify potential output or returns.",
    "liquidity": "How quickly an asset can be bought or sold without significantly moving its price.",
    "ltv": "Lifetime Value: total net profit expected from a customer across their relationship.",
    "mitosis": "Cell division producing two genetically identical daughter cells.",
    "momentum": "Mass times velocity; in markets, the tendency of a trend to continue moving.",
    "osmosis": "Movement of solvent molecules through a semipermeable membrane toward higher solute concentration.",
    "photosynthesis": "Process by which plants convert light energy, water, and CO2 into glucose and oxygen.",
    "positioning": "How a product or brand is uniquely perceived compared to alternatives.",
    "retention": "The share of customers or users who continue returning over time.",
    "roas": "Return On Ad Spend: gross revenue generated divided by advertising cost.",
    "scalability": "Ability of a system or business to handle higher demand without breaking or spiking cost.",
    "slippage": "The difference between expected trade execution price and actual filled price.",
    "sop": "Standard Operating Procedure: documented steps for running a task consistently.",
    "stoichiometry": "Quantitative calculation of reactants and products in chemical reactions.",
    "thesis": "A clear central argument or reason supporting an essay, project, or trade idea.",
    "volatility": "How widely and rapidly a price or value fluctuates over time.",
}


def define_word(word: str) -> dict:
    """Instant offline dictionary lookup with fuzzy spelling suggestions."""
    clean = re.sub(r"\s+", " ", (word or "").strip().lower())
    if not clean:
        return {"ok": False, "detail": "Provide a word to define."}
    if clean in _OFFLINE_DICT:
        return {"ok": True, "word": clean, "definition": _OFFLINE_DICT[clean], "fuzzy": False}
    matches = difflib.get_close_matches(clean, list(_OFFLINE_DICT.keys()), n=3, cutoff=0.6)
    if matches:
        return {
            "ok": True,
            "word": matches[0],
            "query": clean,
            "definition": _OFFLINE_DICT[matches[0]],
            "fuzzy": True,
            "suggestions": matches,
        }
    return {"ok": False, "word": clean, "detail": f"'{clean}' is not in the offline dictionary yet."}


def news_headlines(topic: str = "world", limit: int = 8) -> dict:
    """Fetch public RSS news headlines without requiring any API key."""
    lim = max(1, min(15, int(limit)))
    q = (topic or "world").strip()
    if q.lower() in ("world", "top", "latest", "general", ""):
        url = "https://news.google.com/rss?hl=en-US&gl=US&ceid=US:en"
    else:
        url = f"https://news.google.com/rss/search?q={quote_plus(q)}&hl=en-US&gl=US&ceid=US:en"
    safe, reason = is_safe_public_url(url)
    if not safe:
        return {"ok": False, "detail": reason, "items": []}
    try:
        resp = requests.get(url, headers=_HEADERS, timeout=10)
        resp.raise_for_status()
        root = ElementTree.fromstring(resp.content)
    except Exception as exc:
        return {"ok": False, "detail": f"Could not fetch news feed: {str(exc)[:180]}", "items": []}
    items: list[dict] = []
    for item in root.findall("./channel/item")[:lim]:
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        pub = (item.findtext("pubDate") or "").strip()
        if title:
            items.append({"title": title, "url": link, "published": pub})
    return {"ok": True, "topic": q, "items": items}


def check_site_uptime(url: str, *, timeout: int = 8) -> dict:
    """SSRF-safe HTTP reachability & latency probe."""
    raw = (url or "").strip()
    if raw and not raw.startswith(("http://", "https://")):
        raw = "https://" + raw
    safe, reason = is_safe_public_url(raw)
    if not safe:
        return {"ok": False, "up": False, "url": raw, "detail": reason}
    start = time.monotonic()
    try:
        resp = requests.get(raw, headers=_HEADERS, timeout=max(2, min(20, int(timeout))), allow_redirects=True)
        elapsed_ms = int((time.monotonic() - start) * 1000)
        up = resp.status_code < 500
        return {
            "ok": True,
            "up": up,
            "url": raw,
            "status_code": resp.status_code,
            "latency_ms": elapsed_ms,
            "detail": f"HTTP {resp.status_code} in {elapsed_ms} ms",
        }
    except requests.RequestException as exc:
        elapsed_ms = int((time.monotonic() - start) * 1000)
        return {"ok": True, "up": False, "url": raw, "latency_ms": elapsed_ms, "detail": str(exc)[:180]}


def export_audio_brief(text: str, title: str = "audio-brief", *, out_dir: Path | None = None) -> dict:
    """Write a clean listenable audio brief script (and WAV via local SAPI/pyttsx3 if available)."""
    target_dir = Path(out_dir) if out_dir is not None else DATA_DIR / "reports"
    target_dir.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r"[^a-z0-9]+", "-", (title or "audio-brief").lower()).strip("-")[:48] or "audio-brief"
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    clean_text = strip_credentials((text or "").strip())
    if not clean_text:
        return {"ok": False, "detail": "No text provided for audio brief."}
    script_path = target_dir / f"{slug}-{stamp}.txt"
    script_path.write_text(clean_text, encoding="utf-8")

    # Best-effort offline WAV synthesis without blocking on missing optional engines
    wav_path = target_dir / f"{slug}-{stamp}.wav"
    audio_created = False
    try:
        import pyttsx3  # type: ignore

        engine = pyttsx3.init()
        engine.save_to_file(clean_text[:5000], str(wav_path))
        engine.runAndWait()
        audio_created = wav_path.is_file() and wav_path.stat().st_size > 0
    except Exception:
        audio_created = False

    if audio_created:
        return {"ok": True, "path": str(wav_path), "name": wav_path.name, "format": "wav", "bytes": wav_path.stat().st_size}
    return {
        "ok": True,
        "path": str(script_path),
        "name": script_path.name,
        "format": "txt",
        "bytes": script_path.stat().st_size,
        "note": "Offline WAV engine unavailable; saved ready-to-read audio script.",
    }


def export_training_jsonl(
    turns: list[dict],
    *,
    fmt: str = "alpaca",
    title: str = "zeno-export",
    out_dir: Path | None = None,
) -> dict:
    """Export sanitized conversation turns as JSONL (Alpaca or ShareGPT schema)."""
    target_dir = Path(out_dir) if out_dir is not None else DATA_DIR / "reports"
    target_dir.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r"[^a-z0-9]+", "-", (title or "zeno-export").lower()).strip("-")[:48] or "zeno-export"
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out_path = target_dir / f"{slug}-{fmt}-{stamp}.jsonl"
    schema = (fmt or "alpaca").strip().lower()
    rows: list[str] = []

    pending_user: str | None = None
    for turn in turns or []:
        role = str(turn.get("role") or "").lower()
        content = strip_credentials(str(turn.get("content") or "").strip())
        if not content:
            continue
        if role == "user":
            pending_user = content
        elif role == "assistant" and pending_user is not None:
            if schema == "sharegpt":
                obj = {
                    "conversations": [
                        {"from": "human", "value": pending_user},
                        {"from": "gpt", "value": content},
                    ]
                }
            else:
                obj = {"instruction": pending_user, "input": "", "output": content}
            rows.append(json.dumps(obj, ensure_ascii=False))
            pending_user = None

    out_path.write_text("\n".join(rows) + ("\n" if rows else ""), encoding="utf-8")
    return {
        "ok": True,
        "path": str(out_path),
        "name": out_path.name,
        "format": schema,
        "count": len(rows),
        "bytes": out_path.stat().st_size,
    }
