"""Quick link & text summarizer (SSRF-guarded, works offline, zero LLM lag).

Given a public URL or raw text block, extracts clean prose and returns a
concise 3-bullet takeaway without requiring an API key or browser.
"""
from __future__ import annotations

import html as _html
import re

import requests

from .security_shield import is_safe_public_url

_HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; ZenO-Summarizer/1.0)"}
_MAX_BYTES = 512_000
_URL_ONLY_RE = re.compile(r"^https?://\S+$", re.I)
_TAG_STRIP_RE = re.compile(r"<(script|style|noscript|svg|header|footer|nav)[^>]*>.*?</\1>", re.I | re.S)
_HTML_TAG_RE = re.compile(r"<[^>]+>")


def _extract_prose(raw_html: str) -> str:
    cleaned = _TAG_STRIP_RE.sub(" ", raw_html or "")
    cleaned = _HTML_TAG_RE.sub(" ", cleaned)
    cleaned = _html.unescape(cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def extractive_bullets(text: str, *, max_bullets: int = 3) -> list[str]:
    """Pick the most informative distinct sentences using word-frequency scoring."""
    raw = re.sub(r"\s+", " ", (text or "")).strip()
    if not raw:
        return []
    sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", raw) if 30 <= len(s.strip()) <= 280]
    if not sents:
        return [raw[:220]]

    stop = {
        "the", "and", "for", "that", "with", "this", "from", "are", "was", "were",
        "have", "has", "had", "not", "but", "you", "your", "can", "will", "about",
        "into", "more", "than", "their", "they", "them", "been", "also", "when",
        "what", "which", "would", "there", "some", "could", "other", "just",
    }
    freq: dict[str, int] = {}
    for s in sents:
        for w in re.findall(r"[a-z]{3,}", s.lower()):
            if w not in stop:
                freq[w] = freq.get(w, 0) + 1

    scored: list[tuple[float, int, str]] = []
    for idx, s in enumerate(sents):
        words = [w for w in re.findall(r"[a-z]{3,}", s.lower()) if w not in stop]
        score = sum(freq.get(w, 0) for w in words) / max(1, len(words) ** 0.5)
        if idx == 0:
            score *= 1.15  # Slight lead-sentence bias
        scored.append((score, idx, s))

    top = sorted(scored, key=lambda x: x[0], reverse=True)[:max(1, int(max_bullets))]
    top.sort(key=lambda x: x[1])  # Restore reading order
    return [s for _sc, _i, s in top]


def summarize(target: str, *, timeout: float = 8.0) -> dict:
    """Summarize a public URL or raw text snippet into 3 crisp bullets."""
    raw = (target or "").strip()
    if not raw:
        return {"ok": False, "detail": "Provide text or a URL to summarize.", "text": "Usage: `summarize <url or text>`"}

    source_label = "Text"
    body = raw
    if _URL_ONLY_RE.match(raw):
        safe, reason = is_safe_public_url(raw)
        if not safe:
            return {"ok": False, "detail": reason, "text": f"Blocked: {reason}"}
        try:
            with requests.get(raw, headers=_HEADERS, timeout=timeout, stream=True, allow_redirects=True) as resp:
                if resp.url and resp.url != raw:
                    ok_r, r_reason = is_safe_public_url(resp.url)
                    if not ok_r:
                        return {"ok": False, "detail": r_reason, "text": f"Blocked redirect: {r_reason}"}
                resp.raise_for_status()
                chunks: list[bytes] = []
                total = 0
                for block in resp.iter_content(16384):
                    chunks.append(block)
                    total += len(block)
                    if total >= _MAX_BYTES:
                        break
                html_txt = b"".join(chunks).decode(resp.encoding or "utf-8", errors="replace")
                body = _extract_prose(html_txt)
                source_label = resp.url or raw
        except Exception as exc:
            msg = str(exc)[:180]
            return {"ok": False, "detail": msg, "text": f"Could not fetch {raw}: {msg}"}

    bullets = extractive_bullets(body, max_bullets=3)
    if not bullets:
        return {"ok": False, "detail": "No readable text found.", "text": "No readable text found to summarize."}
    text = f"Summary ({source_label}):\n" + "\n".join(f"- {b}" for b in bullets)
    return {"ok": True, "source": source_label, "bullets": bullets, "text": text}
