"""Lightweight public frontend stack inspector (no browser overhead).

Fetches a public URL through ZenO's SSRF guard (capped at 512 KB) and detects
common frameworks, CSS libraries, 3D/animation engines, fonts, analytics, and
hosting headers from publicly served HTML and HTTP headers.
"""
from __future__ import annotations

import re
from urllib.parse import urlparse

import requests

from .security_shield import is_safe_public_url

_HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; ZenO-Inspector/1.0)"}
_MAX_BYTES = 512_000

_SIGNATURES: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    # (category, label, regex)
    ("framework", "Next.js", re.compile(r"/_next/|__NEXT_DATA__", re.I)),
    ("framework", "Nuxt", re.compile(r"/_nuxt/|__NUXT__", re.I)),
    ("framework", "Svelte / SvelteKit", re.compile(r"__sveltekit|svelte-[a-z0-9]{5,}|data-svelte", re.I)),
    ("framework", "Astro", re.compile(r"astro-island|data-astro-", re.I)),
    ("framework", "React", re.compile(r"data-reactroot|__REACT_DEVTOOLS|react-dom|react\.production", re.I)),
    ("framework", "Vue", re.compile(r"data-v-[a-f0-9]{6,}|vue\.runtime|__vue_app__", re.I)),
    ("framework", "Webflow", re.compile(r"webflow\.js|data-wf-site", re.I)),
    ("framework", "WordPress", re.compile(r"/wp-content/|wp-includes", re.I)),
    ("framework", "Shopify", re.compile(r"cdn\.shopify\.com|Shopify\.theme", re.I)),
    ("css", "Tailwind CSS", re.compile(r"tailwindcss|tailwind\.css|\b(?:flex|grid)\b[^\"']{0,60}\b(?:gap-|px-|py-|bg-slate-|text-zinc-)", re.I)),
    ("css", "Bootstrap", re.compile(r"bootstrap(?:\.min)?\.(?:css|js)", re.I)),
    ("motion_3d", "Three.js", re.compile(r"three(?:\.min|\.module)?\.js|THREE\.(?:Scene|WebGLRenderer)|webglrenderer", re.I)),
    ("motion_3d", "WebGL", re.compile(r"getContext\(['\"]webgl|canvas[^>]*webgl", re.I)),
    ("motion_3d", "GSAP", re.compile(r"gsap(?:\.min)?\.js|ScrollTrigger|cdnjs\.cloudflare\.com/ajax/libs/gsap", re.I)),
    ("motion_3d", "Framer Motion", re.compile(r"framer-motion|data-framer-appear-id|framerusercontent", re.I)),
    ("motion_3d", "Lenis (smooth scroll)", re.compile(r"lenis(?:\.min)?\.js|data-lenis", re.I)),
    ("motion_3d", "Lottie", re.compile(r"lottie-player|lottie\.min\.js|bodymovin", re.I)),
    ("motion_3d", "Spline", re.compile(r"spline-viewer|prod\.spline\.design", re.I)),
    ("fonts", "Google Fonts", re.compile(r"fonts\.googleapis\.com|fonts\.gstatic\.com", re.I)),
    ("fonts", "Adobe Fonts", re.compile(r"use\.typekit\.net", re.I)),
    ("analytics", "Google Analytics / GTM", re.compile(r"googletagmanager\.com|google-analytics\.com|gtag\(", re.I)),
    ("analytics", "Plausible", re.compile(r"plausible\.io/js", re.I)),
    ("analytics", "PostHog", re.compile(r"posthog\.com|us\.i\.posthog\.com", re.I)),
)


def normalize_url(raw: str) -> str:
    text = (raw or "").strip()
    if not text:
        raise ValueError("Please provide a website URL.")
    if not re.match(r"^https?://", text, re.I):
        text = "https://" + text
    parsed = urlparse(text)
    if not parsed.hostname:
        raise ValueError("URL is missing a hostname.")
    return text


def analyze_html(url: str, html: str, headers: dict | None = None) -> dict:
    """Detect frontend technologies from raw HTML and HTTP headers."""
    hdrs = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
    sample = html or ""
    found: dict[str, list[str]] = {
        "framework": [],
        "css": [],
        "motion_3d": [],
        "fonts": [],
        "analytics": [],
        "hosting": [],
    }
    for cat, label, pat in _SIGNATURES:
        if pat.search(sample) and label not in found[cat]:
            found[cat].append(label)

    # Header-based hints
    server = hdrs.get("server", "")
    powered = hdrs.get("x-powered-by", "")
    if "vercel" in server.lower() or "x-vercel-id" in hdrs:
        found["hosting"].append("Vercel")
    if "cloudflare" in server.lower() or "cf-ray" in hdrs:
        found["hosting"].append("Cloudflare")
    if "netlify" in server.lower() or "x-nf-request-id" in hdrs:
        found["hosting"].append("Netlify")
    if "next.js" in powered.lower() and "Next.js" not in found["framework"]:
        found["framework"].append("Next.js")
    if "express" in powered.lower():
        found["hosting"].append("Express")
    if server and not found["hosting"]:
        found["hosting"].append(server[:40])

    title_m = re.search(r"<title[^>]*>(.*?)</title>", sample, re.I | re.S)
    title = re.sub(r"\s+", " ", title_m.group(1)).strip()[:100] if title_m else ""
    script_count = len(re.findall(r"<script\b", sample, re.I))
    style_count = len(re.findall(r"<link[^>]+rel=['\"]?stylesheet", sample, re.I))
    canvas_count = len(re.findall(r"<canvas\b", sample, re.I))

    # SEO / AI-Search (AEO) audit — zero extra HTTP calls.
    meta_desc = bool(re.search(r"<meta[^>]+name=['\"]?description['\"]?[^>]+content=['\"][^'\"]{10,}", sample, re.I))
    h1_count = len(re.findall(r"<h1\b", sample, re.I))
    canonical = bool(re.search(r"<link[^>]+rel=['\"]?canonical['\"]?", sample, re.I))
    og_tags = bool(re.search(r"<meta[^>]+property=['\"]?og:(?:title|description)['\"]?", sample, re.I))
    jsonld_types = sorted({
        t for m in re.findall(r'"@type"\s*:\s*"([A-Za-z0-9_]+)"', sample)
        for t in (m,)
    })[:8]
    seo_gaps: list[str] = []
    if not meta_desc:
        seo_gaps.append("missing meta description")
    if h1_count != 1:
        seo_gaps.append(f"{h1_count} <h1> tags (ideal: 1)")
    if not canonical:
        seo_gaps.append("missing canonical link")
    if not og_tags:
        seo_gaps.append("missing OpenGraph tags")
    if not jsonld_types:
        seo_gaps.append("no JSON-LD schema (LocalBusiness/FAQPage/Product)")
    seo = {
        "meta_description": meta_desc,
        "h1_count": h1_count,
        "canonical": canonical,
        "open_graph": og_tags,
        "jsonld_types": jsonld_types,
        "gaps": seo_gaps,
    }

    summary_lines = [f"Site stack: {url}"]
    if title:
        summary_lines.append(f"Title: {title}")
    labels = (
        ("Framework", found["framework"]),
        ("Styling", found["css"]),
        ("3D / Motion", found["motion_3d"]),
        ("Fonts", found["fonts"]),
        ("Analytics", found["analytics"]),
        ("Hosting / Edge", found["hosting"]),
    )
    any_hit = False
    for heading, items in labels:
        if items:
            summary_lines.append(f"- {heading}: {', '.join(items)}")
            any_hit = True
    if not any_hit:
        summary_lines.append("- No common framework signatures detected in the initial HTML (may be client-rendered).")
    summary_lines.append(
        "SEO / AI Search: "
        + (f"Schema ({', '.join(jsonld_types)})" if jsonld_types else "No JSON-LD schema")
        + (f" · Gaps: {', '.join(seo_gaps)}" if seo_gaps else " · All baseline checks passed")
    )
    extra = f"Assets in initial HTML: {script_count} scripts, {style_count} stylesheets"
    if canvas_count:
        extra += f", {canvas_count} canvas element(s)"
    summary_lines.append(extra)

    return {
        "ok": True,
        "url": url,
        "title": title,
        "stack": found,
        "seo": seo,
        "scripts": script_count,
        "stylesheets": style_count,
        "canvases": canvas_count,
        "text": "\n".join(summary_lines),
    }


def inspect_site(raw_url: str, *, timeout: float = 8.0) -> dict:
    """Fetch a public website safely and return its detected frontend stack."""
    url = normalize_url(raw_url)
    safe, reason = is_safe_public_url(url)
    if not safe:
        return {"ok": False, "detail": reason, "text": f"Blocked: {reason}"}
    try:
        with requests.get(url, headers=_HEADERS, timeout=timeout, stream=True, allow_redirects=True) as resp:
            if resp.url and resp.url != url:
                ok_redir, redir_reason = is_safe_public_url(resp.url)
                if not ok_redir:
                    return {"ok": False, "detail": redir_reason, "text": f"Blocked redirect: {redir_reason}"}
            resp.raise_for_status()
            chunks: list[bytes] = []
            total = 0
            for block in resp.iter_content(16384):
                chunks.append(block)
                total += len(block)
                if total >= _MAX_BYTES:
                    break
            body = b"".join(chunks).decode(resp.encoding or "utf-8", errors="replace")
            return analyze_html(resp.url or url, body, dict(resp.headers))
    except Exception as exc:
        msg = str(exc)[:180]
        return {"ok": False, "detail": msg, "text": f"Could not inspect {url}: {msg}"}
