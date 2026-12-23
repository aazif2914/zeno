"""Logged-in browser profile worker for watching Instagram accounts.

The USER logs in themselves in a visible browser window (password/2FA
never touch ZENO code). After that, a worker using the installed
system Chrome (via Playwright, no bundled-browser download needed)
visits only allowlisted, approved accounts, slowly and under caps, and
stores visible captions as sourced knowledge.

Honest limits: automated browsing may violate Instagram's terms and can
get accounts flagged — cadence stays conservative, sessions expire, and
the worker reports exactly what it could not see. Optional dependency:
`pip install playwright` (uses your installed Chrome/Edge, ~no download).
"""
from __future__ import annotations

import os
import re
import shutil
import sys
import time
from pathlib import Path

from .config import DATA_DIR

PROFILE_DIR = DATA_DIR / "browser_profile"
LOGIN_URL = "https://www.instagram.com/accounts/login/"
_POST_HREF_RE = re.compile(r'href="/(?:p|reel)/([\w-]+)/"')


def profile_dir() -> Path:
    return PROFILE_DIR


def chrome_executable() -> str:
    """Locate system Chrome/Chromium/Edge; empty string means use channel."""
    candidates = []
    if sys.platform == "win32":
        pf = os.environ.get("ProgramFiles", r"C:\Program Files")
        pfx86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
        local = os.environ.get("LOCALAPPDATA", "")
        candidates += [
            Path(pf) / "Google/Chrome/Application/chrome.exe",
            Path(pfx86) / "Google/Chrome/Application/chrome.exe",
            Path(local) / "Google/Chrome/Application/chrome.exe" if local else Path("x"),
            Path(pf) / "Microsoft/Edge/Application/msedge.exe",
            Path(pfx86) / "Microsoft/Edge/Application/msedge.exe",
        ]
    elif sys.platform == "darwin":
        candidates += [Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
                       Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge")]
    else:
        for name in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge"):
            found = shutil.which(name)
            if found:
                return found
        return ""
    for c in candidates:
        if c.exists():
            return str(c)
    return ""


def has_session() -> bool:
    """Soft check: a non-empty Chrome Cookies store exists in the profile."""
    base = profile_dir()
    if not base.exists():
        return False
    for rel in ("Default/Cookies", "Default/Network/Cookies", "Cookies"):
        f = base / rel
        try:
            if f.exists() and f.stat().st_size > 0:
                return True
        except OSError:
            continue
    return any(base.rglob("Cookies"))


def extract_post_links(html: str, cap: int = 50) -> list[str]:
    seen: list[str] = []
    for pid in _POST_HREF_RE.findall(html or ""):
        if pid not in seen:
            seen.append(pid)
        if len(seen) >= cap:
            break
    return seen


def plan_posts(links: list[str], cap: int) -> list[str]:
    return links[:max(0, int(cap))]


def _launch(pw, headless: bool):
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    exe = chrome_executable()
    kwargs = {"headless": headless,
              "args": ["--disable-blink-features=AutomationControlled"]}
    if exe:
        kwargs["executable_path"] = exe
    else:
        kwargs["channel"] = "chrome"
    return pw.chromium.launch_persistent_context(str(PROFILE_DIR), **kwargs)


def open_login(out=print, input_fn=input) -> bool:
    """Open a visible browser for the USER to log in themselves."""
    if not (sys.stdin is not None and sys.stdin.isatty()):
        out("[instagram] login needs an interactive terminal — run ZENO "
            "in a real console window, then `instagram login`.")
        return False
    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        out("[instagram] Playwright not installed: "
            "pip install playwright (uses your system Chrome).")
        return False
    try:
        with sync_playwright() as pw:
            ctx = _launch(pw, headless=False)
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto(LOGIN_URL, timeout=60000)
            out("[instagram] a browser window is open — log in yourself "
                "(password/2FA stay with you; ZENO never sees them).")
            try:
                input_fn("Press Enter here AFTER you are logged in… ")
            except (EOFError, KeyboardInterrupt):
                pass
            ok = has_session()
            ctx.close()
            out("[instagram] login session saved in the ZENO browser profile."
                if ok else "[instagram] no session detected yet — you can retry "
                           "`instagram login` (profile keeps partial progress).")
            return ok
    except Exception as e:  # noqa: BLE001
        out(f"[instagram] could not open browser ({e}). Install Google Chrome "
            "or Edge, or: pip install playwright")
        return False


def scrape_account(memory, handle: str, cap: int = 20, out=print,
                   delay_s: float = 2.0) -> dict:
    """Watch one allowlisted account in the logged-in profile. Read-only."""
    from .learning import instagram_handle, store_learned

    h = instagram_handle(handle)
    if not has_session():
        return {"ok": False, "handle": h, "reason": "not_logged_in",
                "note": "Run `instagram login` first (you log in yourself)."}
    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        return {"ok": False, "handle": h, "reason": "playwright_missing",
                "note": "pip install playwright (uses system Chrome)."}
    learned, checked = 0, 0
    try:
        with sync_playwright() as pw:
            ctx = _launch(pw, headless=True)
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto(f"https://www.instagram.com/{h}/", timeout=60000)
            page.wait_for_timeout(2500)
            links: list[str] = []
            # Slow scrolls, bounded by cap; collect post/reel ids as they appear.
            for _round in range(max(1, cap // 12 + 1)):
                links = extract_post_links(page.content(), cap=max(cap * 3, cap))
                if len(links) >= cap:
                    break
                page.mouse.wheel(0, 1600)
                page.wait_for_timeout(1800)
            for pid in plan_posts(links, cap):
                url = f"https://www.instagram.com/p/{pid}/"
                if memory.knowledge_seen("instagram", pid):
                    continue
                page.goto(url, timeout=60000)
                page.wait_for_timeout(2000)
                html = page.content()
                caption = ""
                m = re.search(r'<meta property="og:description" content="(.*?)"', html, re.S)
                if m:
                    caption = re.sub(r"&quot;", '"', m.group(1))
                body = caption or "(post visible in logged-in session; caption not extracted)"
                res = store_learned(memory, "instagram", pid, url, f"@{h}", body)
                checked += 1
                learned += 1 if res.get("new") else 0
                time.sleep(delay_s)
            ctx.close()
    except Exception as e:  # noqa: BLE001 - worker degrades honestly
        return {"ok": False, "handle": h, "reason": "browser_error", "note": str(e)[:200]}
    memory.audit("browser-worker", "watch:instagram", f"@{h} learned={learned}")
    return {"ok": True, "handle": h, "visible_posts": len(plan_posts(links, cap)),
            "checked": checked, "new_learned": learned,
            "note": "" if links else "No posts visible — account may be private "
                                     "or the session needs re-login."}
