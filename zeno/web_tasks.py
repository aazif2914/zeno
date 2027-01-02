"""Phase C (browser half) — web tasks with the system-Chrome Playwright engine.

Read tasks (visit + extract) run immediately. Action tasks (click/fill/
submit steps) are approval-gated by the caller (kind=web_action) and are
executed on approve with the user's logged profile or a fresh headless
profile — never with stored passwords.
"""
from __future__ import annotations

import re
import sys
import time
from html.parser import HTMLParser

from .browser_profile import PROFILE_DIR, chrome_executable
from .config import DATA_DIR

WEB_PROFILE_DIR = DATA_DIR / "web_profile"


class _TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts: list[str] = []
        self.title = ""
        self._skip = False
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript"):
            self._skip = True
        if tag == "title":
            self._in_title = True

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript"):
            self._skip = False
        if tag == "title":
            self._in_title = False

    def handle_data(self, data):
        t = data.strip()
        if not t or self._skip:
            return
        if self._in_title:
            self.title = t
        self.parts.append(t)


def extract_text(html: str, max_chars: int = 4000) -> dict:
    """Pure HTML -> {title, text} (stdlib parser; used by fetch + tests)."""
    p = _TextExtractor()
    try:
        p.feed(html or "")
    except Exception:
        pass
    text = " ".join(p.parts)
    text = re.sub(r"\s+", " ", text).strip()
    return {"title": p.title, "text": text[:max_chars]}


def fetch_page(url: str) -> dict:
    """Lightweight HTTP read (no browser). Honest on failures."""
    import requests

    try:
        r = requests.get(url, headers={"User-Agent": "Mozilla/5.0 (ZENO web)"},
                         timeout=25)
        ctype = r.headers.get("Content-Type", "")
        if "html" not in ctype and "text" not in ctype:
            return {"ok": False, "detail": f"non-text content: {ctype}"}
        got = extract_text(r.text)
        return {"ok": r.status_code < 400, "status": r.status_code, **got}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "detail": str(e)[:200]}


def _launch(pw, headless: bool = True):
    WEB_PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    exe = chrome_executable()
    kwargs = {"headless": headless}
    if exe:
        kwargs["executable_path"] = exe
    else:
        kwargs["channel"] = "chrome"
    return pw.chromium.launch_persistent_context(str(WEB_PROFILE_DIR), **kwargs)


def run_steps(steps: list[dict], headless: bool = True) -> dict:
    """Execute reviewed steps in order and stop on the first failure."""
    if not steps or len(steps) > 12:
        return {"ok": False, "detail": "Use 1–12 browser steps.", "results": []}
    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        return {"ok": False, "detail": "playwright not installed "
                                       "(pip install playwright)"}
    results = []
    try:
        with sync_playwright() as pw:
            ctx = _launch(pw, headless=headless)
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            from .browser_agent import page_labels
            from .verification import normalize, visible_change
            import time
            checked = False
            before = None
            for index, step in enumerate(steps):
                do = str(step.get("do") or "").lower()
                try:
                    if do in ("goto", "click", "fill"):
                        checked = False
                        before = page_labels(page) if any(s.get("do")=="verify" for s in steps) else None
                        if do in ("click", "fill") and before:
                            upcoming = next((s for s in steps[index+1:]
                                             if s.get("do") not in ("wait", "extract_text")), {})
                            if (upcoming.get("do")=="verify" and
                                    normalize(upcoming.get("label","")) in map(normalize, before)):
                                raise ValueError("The expected heading already exists. Skipped the action.")
                    if do == "goto":
                        from .studio import website

                        response = page.goto(website(str(step.get("url") or "")), timeout=25000)
                        if response is not None and response.status >= 400:
                            raise ValueError(f"Page returned HTTP {response.status}.")
                    elif do == "click":
                        page.click(str(step.get("selector") or ""), timeout=15000)
                    elif do == "fill":
                        page.fill(str(step.get("selector") or ""),
                                  str(step.get("text") or ""), timeout=15000)
                    elif do == "wait":
                        seconds = float(step.get("seconds", 1))
                        if not 0 <= seconds <= 15:
                            raise ValueError("Wait must be between 0 and 15 seconds.")
                        page.wait_for_timeout(int(seconds * 1000))
                    elif do == "verify":
                        expected = step.get("label", "")
                        if before is None or not expected:
                            raise ValueError("Verification needs a preceding action and expected heading.")
                        deadline = time.monotonic()+4
                        while time.monotonic() < deadline:
                            if visible_change(before, page_labels(page), expected):
                                page.wait_for_timeout(180)
                                if visible_change(before, page_labels(page), expected):
                                    checked = True
                                    break
                            page.wait_for_timeout(150)
                        if not checked:
                            raise ValueError("A new matching heading was not verified.")
                        before = None
                    elif do == "extract_text":
                        got = extract_text(page.content())
                        results.append({"step": step, "ok": True,
                                        "title": got["title"],
                                        "text": got["text"][:2000]})
                        continue
                    else:
                        raise ValueError(f"Unknown step {do!r}.")
                    results.append({"step": step, "ok": True})
                except Exception as e:  # noqa: BLE001
                    results.append({"step": step, "ok": False,
                                    "detail": str(e)[:200]})
                    break
            ctx.close()
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "detail": str(e)[:250], "results": results}
    done = sum(bool(result.get("ok")) for result in results)
    if done != len(steps):
        return {"ok": False, "detail": f"Stopped after {done} of {len(steps)} completed steps.",
                "completed": done, "results": results}
    return {"ok": True, "completed": done, "results": results, "verified": checked}


def parse_steps(text: str) -> list[dict]:
    """'goto <url> ; fill #q <text> ; click <sel> ; wait 2 ; extract'
    Mirrors the macro DSL shape for browser tasks."""
    steps = []
    for raw in (text or "").split(";"):
        s = raw.strip()
        if not s:
            continue
        low = s.lower()
        if low.startswith("goto "):
            steps.append({"do": "goto", "url": s[5:].strip()})
        elif low.startswith("fill "):
            rest = s[5:].strip()
            bits = rest.split(None, 1)
            steps.append({"do": "fill", "selector": bits[0],
                          "text": bits[1] if len(bits) > 1 else ""})
        elif low.startswith("click "):
            steps.append({"do": "click", "selector": s[6:].strip()})
        elif low.startswith("wait "):
            try:
                steps.append({"do": "wait", "seconds": float(s[5:])})
            except ValueError:
                steps.append({"do": "unknown", "raw": s})
        elif low.startswith("verify ") and s[7:].strip():
            steps.append({"do": "verify", "label": s[7:].strip()})
        elif low == "extract" or low.startswith("extract_text"):
            steps.append({"do": "extract_text"})
        else:
            steps.append({"do": "unknown", "raw": s})
    return steps
