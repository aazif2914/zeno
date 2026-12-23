"""Small, explicit desktop utilities. Nothing here runs on a background schedule."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, TimeoutError
from datetime import datetime
import os
from pathlib import Path
import re
import subprocess
import threading
import time
from urllib.parse import quote, urljoin, urlsplit
import uuid

import requests

from .config import hidden_subprocess_kwargs
from .private_text import mask_secrets
from .security_shield import is_safe_public_url

_POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix="zeno-browser")
_BROWSER = threading.Lock()
_LIMIT = threading.Lock()
_LAST_CALL = {}
_MEDIA_LOCK = threading.Lock()
_JOBS = {}


def _limit(key: str, seconds: int = 30) -> None:
    with _LIMIT:
        now=time.monotonic()
        if now-_LAST_CALL.get(key,float("-inf"))<seconds:
            raise ValueError("Wait before running this check again.")
        _LAST_CALL[key]=now


def _session():
    session=requests.Session()
    session.trust_env=False
    return session


def speed_sample() -> dict:
    _limit("speed")
    maximum=1_000_000
    started=time.perf_counter()
    with _session() as session, session.get("https://speed.cloudflare.com/__down",
            params={"bytes":maximum,"nonce":uuid.uuid4().hex},timeout=(5,10),stream=True,
            allow_redirects=False) as response:
        response.raise_for_status()
        first=time.perf_counter()
        size=0
        for chunk in response.iter_content(32768):
            size+=len(chunk)
            if size>=maximum:
                break
    elapsed=time.perf_counter()-started
    if size<maximum:
        raise ValueError("The server returned an incomplete download sample.")
    return {"ok":True,"detail":f"Cloudflare download sample · {size*8/elapsed/1e6:.1f} Mbps over {elapsed:.2f} s. "
        f"HTTP response headers arrived after {(first-started)*1000:.0f} ms."}


def check_breaches(email: str) -> dict:
    if not re.fullmatch(r"[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+",email) or len(email)>254:
        raise ValueError("Enter your email address.")
    key=os.getenv("HIBP_API_KEY","").strip()
    if not key:
        raise ValueError("Set HIBP_API_KEY to use the official breach lookup.")
    _limit("breaches")
    with _session() as session:
        response=session.get("https://haveibeenpwned.com/api/v3/breachedaccount/"+quote(email,safe=""),
            headers={"hibp-api-key":key,"User-Agent":"Zeno Desktop"},params={"truncateResponse":"true"},
            timeout=(5,12),allow_redirects=False)
    if response.status_code==404:
        return {"ok":True,"detail":"No matching breaches were returned for this address."}
    if response.status_code!=200:
        raise ValueError("The breach lookup did not complete (HTTP "+str(response.status_code)+").")
    names=", ".join(mask_secrets(str(x.get("Name",""))) for x in response.json()[:20] if isinstance(x,dict))
    return {"ok":True,"detail":"Known breach names shown by the provider · "+names}


def _browser_target(url: str) -> str:
    if len(url)>2048 or not url.startswith("https://") or urlsplit(url).username or urlsplit(url).password:
        raise ValueError("Enter a public HTTPS address without a username or password.")
    ok, reason=is_safe_public_url(url)
    if not ok:
        raise ValueError(reason)
    return url


def _same_origin(first: str, second: str) -> bool:
    a, b = urlsplit(first), urlsplit(second)
    return a.scheme == b.scheme == "https" and (a.hostname, a.port or 443) == (b.hostname, b.port or 443)


def _browser_worker(profile: Path, url: str, link: str = "") -> dict:
    from .browser_profile import chrome_executable
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise ValueError("Install the optional Playwright dependency first.") from exc

    executable=chrome_executable()
    if not executable:
        raise ValueError("Install Chrome or Edge to use the isolated browser profile.")
    profile.mkdir(parents=True,exist_ok=True)
    with sync_playwright() as driver:
        context=driver.chromium.launch_persistent_context(
            str(profile), executable_path=executable, headless=True, accept_downloads=False,
            timeout=10000, service_workers="block",
            args=["--disable-background-networking","--no-first-run"],
        )
        def allow(route):
            target = route.request.url
            if (route.request.method not in ("GET", "HEAD") or not target.startswith("https://")
                    or not is_safe_public_url(target)[0]
                    or (link and route.request.is_navigation_request() and not _same_origin(url, target))):
                route.abort()
            else:
                route.continue_()
        context.route("**/*",allow)
        try:
            page=context.pages[0]
            response = page.goto(url,wait_until="domcontentloaded",timeout=12000)
            if response is None or not response.ok:
                raise ValueError("The page did not return a successful response.")
            if link:
                target = page.get_by_role("link", name=link, exact=True)
                if target.count() != 1 or not target.is_visible():
                    raise ValueError("The approved link is missing, hidden or ambiguous.")
                href = target.get_attribute("href") or ""
                destination = _browser_target(urljoin(page.url, href))
                if not href or href.startswith("#") or not _same_origin(url, destination):
                    raise ValueError("The approved link no longer leads to the same website.")
                # Navigation only. Never dispatch the element's scripts or submit a form.
                response = page.goto(destination, wait_until="domcontentloaded", timeout=8500)
                if response is None or not response.ok or not _same_origin(url, page.url):
                    raise ValueError("The approved page could not be opened.")
            title = mask_secrets(page.title())[:160]
            text = page.locator("main, article, body").first.inner_text(timeout=4500).strip()
            options = []
            if not link:
                for row in page.get_by_role("link").evaluate_all(
                    "(links) => links.slice(0, 40).map(a => [a.getAttribute('aria-label') || a.innerText, a.href])"
                ):
                    name, href = row
                    if _same_origin(page.url, href) and 1 <= len(name.strip()) <= 110:
                        label = mask_secrets(name.strip())
                        if label not in options:
                            options.append(label)
            detail = title + "\n\n" + mask_secrets(text)[:2200]
            if options:
                detail += "\n\nSame-site links:\n" + "\n".join(options[:12])
            return {"ok": True, "detail": detail}
        finally:
            context.close()


def browser_task(profile: Path, url: str, operation: str, link: str = "") -> dict:
    from .browser_profile import chrome_executable

    url=_browser_target(url)
    if operation=="open":
        executable=chrome_executable()
        if not executable:
            raise ValueError("Install Chrome or Edge first.")
        profile.mkdir(parents=True,exist_ok=True)
        subprocess.Popen([executable, "--user-data-dir="+str(profile), "--no-first-run", url],
                         **(hidden_subprocess_kwargs() if os.name!="nt" else {}))
        return {"ok":True,"detail":"Opened the dedicated browser profile for manual browsing and sign-in."}
    if operation not in ("inspect", "follow") or (operation == "follow" and not link):
        raise ValueError("Choose a browser operation.")
    if not _BROWSER.acquire(blocking=False):
        raise ValueError("An isolated browser read is already running.")
    try:
        future=_POOL.submit(_browser_worker, profile, url, link)
    except RuntimeError:
        _BROWSER.release()
        raise
    future.add_done_callback(lambda _: _BROWSER.release())
    try:
        return future.result(timeout=29)
    except TimeoutError:
        raise ValueError("Browser inspection timed out. Wait for the worker before retrying.") from None
    except Exception as error:
        if isinstance(error,ValueError):
            raise
        raise ValueError("Browser inspection failed. Close the dedicated browser before inspecting a page.") from None


def browser_link_request(url: str, link: str) -> tuple[str, str]:
    url = _browser_target(url)
    if not link.strip() or len(link.strip()) > 110 or mask_secrets(link) != link or mask_secrets(url) != url:
        raise ValueError("Enter the visible name of one same-site link, and leave credentials out of the request.")
    return url, " ".join(link.split())


def _srt_time(seconds: float) -> str:
    elapsed=max(0,round(seconds*1000))
    minutes, leftover=divmod(elapsed,60_000)
    hours, minutes=divmod(minutes,60)
    seconds, ms=divmod(leftover,1000)
    return f"{hours:02}:{minutes:02}:{seconds:02},{ms:03}"


def english_subtitles(path: Path) -> str:
    from .ears import _whisper_model

    if not path.is_file() or path.suffix.lower() not in {".mp4",".mkv",".wav",".mp3",".mov",".m4a",".webm"}:
        raise ValueError("Choose an existing video or audio file.")
    if path.stat().st_size > 300_000_000:
        raise ValueError("Choose media smaller than 300 MB.")
    try:
        model=_whisper_model("base",local_only=True)
    except Exception:
        raise ValueError("Install the local multilingual Whisper base model before translating captions.") from None
    segments,_=model.transcribe(str(path),task="translate",vad_filter=True,beam_size=1)
    lines=[]
    for segment in segments:
        content=mask_secrets(segment.text.strip())
        if content:
            lines.append(f"{len(lines)+1}\n{_srt_time(segment.start)} --> {_srt_time(segment.end)}\n{content}")
        if len(lines)>=2000:
            raise ValueError("This file is too long for one subtitle job. Split it into shorter clips.")
    if not lines:
        raise ValueError("Whisper did not find speech to translate.")
    return "\n\n".join(lines)+"\n"


def start_translation(path: Path, output_dir: Path) -> dict:
    owner=output_dir.resolve()
    with _MEDIA_LOCK:
        if any(row["state"]=="running" for row in _JOBS.values()):
            raise ValueError("A subtitle job is already running.")
        job_id=uuid.uuid4().hex
        _JOBS[job_id]={"state":"running","owner":owner,"title":"English subtitles"}
        while len(_JOBS)>24:
            del _JOBS[next(iter(_JOBS))]
    def job():
        try:
            result=english_subtitles(path)
            owner.mkdir(parents=True,exist_ok=True)
            outfile=owner/f"subtitles-{job_id}.srt"
            outfile.write_text(result,encoding="utf-8")
            state, detail="done","English subtitles are ready."
        except ValueError as error:
            state, detail="failed",mask_secrets(str(error))
        except Exception:
            state, detail="failed","The subtitle job could not decode or translate the file."
        with _MEDIA_LOCK:
            _JOBS[job_id].update(state=state,detail=detail)
    threading.Thread(target=job,daemon=True,name="zeno-subtitles").start()
    return {"ok":True,"id":job_id,"state":"running"}


def translation_status(job_id: str, output_dir: Path) -> dict:
    if not re.fullmatch(r"[0-9a-f]{32}",job_id):
        raise ValueError("Choose a valid subtitle job.")
    owner=output_dir.resolve()
    with _MEDIA_LOCK:
        job=_JOBS.get(job_id)
        if job and job["owner"]!=owner:
            raise ValueError("Subtitle job not found in this workspace.")
        data={key:value for key,value in job.items() if key!="owner"} if job else None
    result=owner/f"subtitles-{job_id}.srt"
    if result.is_file():
        return {**(data or {}),"ok":True,"state":"done","srt":result.read_text(encoding="utf-8")}
    if data:
        return {"ok":True,**data}
    raise ValueError("Subtitle job interrupted or unavailable. Start it again.")



DRAFT_STEPS = {
    "daily-brief": "Read today's briefing",
    "list-reminders": "List pending reminders",
    "review-brain": "Review Second Brain notes",
    "check-system": "Check local system status",
}


def write_skill_draft(output_dir: Path, title: str, steps: list) -> dict:
    import json

    title=title.strip()
    if not title or len(title)>80 or not isinstance(steps,list) or not 1<=len(steps)<=6:
        raise ValueError("Name the skill draft and choose one to six steps.")
    if any(not isinstance(step,str) or step not in DRAFT_STEPS for step in steps):
        raise ValueError("Choose only the listed read-only steps.")
    draft={"status":"draft","title":mask_secrets(title),"steps":steps}
    output_dir.mkdir(parents=True,exist_ok=True)
    file=output_dir/f"skill-draft-{uuid.uuid4().hex}.json"
    file.write_text(json.dumps(draft,indent=2),encoding="utf-8")
    return {"ok":True,"detail":"Saved a reviewable skill draft. No command was executed.",
            "draft":draft,"filename":file.name}
