"""Watch a YouTube video, extract its design, build an original website.

Pipeline (original implementation): learn the video (captions -> sourced
facts, existing learning pipeline) + sampled frames (thumbnail always,
yt-dlp/ffmpeg frames when available) -> vision design notes per frame ->
LLM generates an original one-page site in that style -> written under
data/sites/<slug>/ and opened as a preview. Builds run as background jobs
so voice commands ack instantly and announce completion when ready.
Designs are inspired-by rebuilds: layout/style language only, never the
source video's copyrighted assets or verbatim copy.
"""
from __future__ import annotations

import base64
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

import requests

from .config import DATA_DIR, hidden_subprocess_kwargs, load_settings, resolve_key
from .private_text import mask_secrets
from .providers.base import ProviderError
from .providers.router import call_brain

_jobs: dict[str, dict] = {}
_jobs_lock = threading.Lock()


def last_job(job_id: str = "") -> dict:
    with _jobs_lock:
        key = job_id or next(reversed(_jobs), "")
        return dict(_jobs.get(key) or {"id": key, "status": "idle"})


def recent_jobs() -> list[dict]:
    with _jobs_lock:
        return [dict(job) for job in reversed(tuple(_jobs.values()))][:20]


def slugify(text: str, fallback: str = "site") -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return slug[:48].strip("-") or fallback


def _unique_site_dir(title: str) -> Path:
    base = DATA_DIR / "sites" / slugify(title)
    try:
        base.mkdir(parents=True)
        return base
    except FileExistsError:
        unique = base.with_name(f"{base.name}-{uuid.uuid4().hex[:10]}")
        unique.mkdir()
        return unique


def _download_video(url: str, work_dir: Path) -> Path | None:
    """Download a <=360p mp4 via yt-dlp (in-process first, PATH fallback)."""
    video_file = work_dir / "video.mp4"
    try:
        import yt_dlp  # type: ignore

        opts = {
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "format": "bv*[height<=360]+ba/best[height<=360]/worst",
            "merge_output_format": "mp4",
            "outtmpl": str(video_file),
        }
        with yt_dlp.YoutubeDL(opts) as ydl:
            ydl.download([url])
        if video_file.exists() and video_file.stat().st_size > 10000:
            return video_file
    except Exception:
        pass
    ytdlp = shutil.which("yt-dlp")
    if not ytdlp:
        return None
    try:
        subprocess.run(
            [ytdlp, "-f", "bv*[height<=360]+ba/besta[height<=360]/worst",
             "--merge-output-format", "mp4", "-o", str(video_file), url],
            capture_output=True, text=True, timeout=600, **hidden_subprocess_kwargs())
    except Exception:
        return None
    if video_file.exists() and video_file.stat().st_size > 10000:
        return video_file
    return None


def _prepare_clip(video_file: Path, out: Path, max_seconds: float) -> Path | None:
    """Trim/transcode a short clip (ultrafast 360p) for native video models."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return video_file if video_file.stat().st_size <= 18_000_000 else None
    try:
        subprocess.run(
            [ffmpeg, "-y", "-i", str(video_file), "-t", f"{max_seconds:.0f}",
             "-vf", "scale=640:-2", "-c:v", "libx264", "-preset", "ultrafast",
             "-c:a", "aac", str(out)],
            capture_output=True, text=True, timeout=300, **hidden_subprocess_kwargs())
    except Exception:
        return None
    if out.exists() and out.stat().st_size > 10000:
        return out
    return None


def extract_frames(url: str, work_dir: Path, max_frames: int = 5) -> list[Path]:
    """Thumbnail (always) + sampled video frames via yt-dlp/ffmpeg when present."""
    from .learning import youtube_video_id

    frames: list[Path] = []
    vid = youtube_video_id(url) or ""
    work_dir.mkdir(parents=True, exist_ok=True)
    if vid:
        thumb = work_dir / f"thumb_{vid}.jpg"
        try:
            r = requests.get(f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg", timeout=25)
            if r.status_code == 200 and len(r.content) > 5000:
                thumb.write_bytes(r.content)
                frames.append(thumb)
        except Exception:
            pass
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg and vid:
        video_file = _download_video(url, work_dir)
        if video_file is not None:
            duration = 0.0
            ffprobe = shutil.which("ffprobe")
            if ffprobe:
                try:
                    pr = subprocess.run(
                        [ffprobe, "-v", "error", "-show_entries", "format=duration",
                         "-of", "csv=p=0", str(video_file)],
                        capture_output=True, text=True, timeout=30, **hidden_subprocess_kwargs())
                    duration = float((pr.stdout or "0").strip() or 0)
                except Exception:
                    duration = 0.0
            offsets = [5.0, 30.0, 60.0, 90.0] if not duration else \
                [max(1.0, duration * p) for p in (0.08, 0.35, 0.6, 0.85)]
            for i, at in enumerate(offsets):
                frame = work_dir / f"frame{i}.jpg"
                try:
                    subprocess.run(
                        [ffmpeg, "-y", "-ss", f"{at:.1f}", "-i", str(video_file),
                         "-frames:v", "1", "-q:v", "3", str(frame)],
                        capture_output=True, text=True, timeout=60, **hidden_subprocess_kwargs())
                except Exception:
                    continue
                if frame.exists() and frame.stat().st_size > 3000:
                    frames.append(frame)
    return frames[:max_frames]


def describe_frame(path: Path) -> str:
    """Vision-describe one frame's design (service vision, then direct keys)."""
    from .providers.direct import call_direct
    from .providers.opencode_service import call_service
    from .screen import _vision_png

    try:
        b64 = base64.b64encode(_vision_png(path.read_bytes())).decode()
    except Exception:
        return ""
    prompt = ("Describe the visual design shown in this frame for rebuilding a "
              "similar website: layout, sections, colors, typography style, "
              "imagery and UI elements. Concise bullet points, only what is visible.")
    model = load_settings().get("default_model") or ""
    try:
        res = call_service(prompt, None, model, image_b64=b64)
        if res.get("content"):
            return str(res["content"])[:1500]
    except Exception:
        pass
    for p in ("gemini", "claude", "openai"):
        if resolve_key(p):
            try:
                res = call_direct(p, prompt, None, image_b64=b64)
                if res.get("content"):
                    return str(res["content"])[:1500]
            except Exception:
                continue
    return ""


_VIDEO_IGNORE_MARKERS = (
    "no video", "no file attached", "cannot see the video", "can't see the video",
    "no attachment", "i don't see a video", "i do not see a video",
    "video is not attached", "no media attached",
)

_LEARN_PROMPT = (
    "Watch this video carefully and write learning notes for the viewer. "
    "Structure: (1) what is shown on screen at each stage with timestamps, "
    "(2) key concepts explained, (3) step-by-step actions or code/settings "
    "visible on screen, (4) main takeaways. Be specific: quote important "
    "on-screen text/code. If you cannot see any video, say exactly: "
    "'I cannot see the video'."
)


def describe_video_native(video_path: Path, transcript: str = "") -> tuple[str, str]:
    """Try true video understanding; return (notes, via) or ('', '').

    Order: Gemini direct video (needs a Gemini key) -> OpenCode desktop
    service session with a video attachment (verified: responses that say
    they cannot see a video, or are empty, are treated as failures because
    the service silently drops unsupported attachment shapes).
    """
    prompt = _LEARN_PROMPT
    if transcript:
        prompt += f"\n\nTranscript excerpt (for context):\n{transcript[:3500]}"
    # 1) Gemini direct video (trimmed clip, inline base64).
    if resolve_key("gemini"):
        clip = _prepare_clip(video_path, video_path.with_name("clip_gemini.mp4"), 180)
        if clip is not None and clip.stat().st_size <= 18_000_000:
            try:
                from .providers.direct import call_direct_video

                res = call_direct_video(
                    prompt, base64.b64encode(clip.read_bytes()).decode())
                text = str(res.get("content") or "").strip()
                if text and not any(mk in text.lower() for mk in _VIDEO_IGNORE_MARKERS):
                    return text[:6000], "gemini-video"
            except Exception:
                pass
    # 2) Desktop service session with video attachment (small clip only).
    clip = _prepare_clip(video_path, video_path.with_name("clip_service.mp4"), 90)
    if clip is not None and clip.stat().st_size <= 8_000_000:
        try:
            from .providers.opencode_service import call_service

            res = call_service(
                prompt, None, load_settings().get("default_model") or "",
                video_b64=base64.b64encode(clip.read_bytes()).decode(),
                video_mime="video/mp4", deadline_s=240)
            text = str(res.get("content") or "").strip()
            if text and not any(mk in text.lower() for mk in _VIDEO_IGNORE_MARKERS):
                return text[:6000], "service-video"
        except Exception:
            pass
    return "", ""


def watch_and_learn(memory, url: str) -> dict:
    """Watch a YouTube video and learn it: captions + (native video | frames).

    Saves timestamped structured notes as sourced memory facts so later
    questions (`memory about ...`, chat) answer from what was seen/learned.
    Returns {ok, title, via, facts, detail, speak}.
    """
    from .learning import _yt_transcript, _yt_video_meta, learn_youtube_video, youtube_video_id

    vid = youtube_video_id(url or "")
    if not vid:
        return {"ok": False, "detail": "not a recognisable YouTube URL", "path": ""}
    try:
        learned = learn_youtube_video(memory, url)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "detail": str(e)[:200], "path": ""}
    title = _video_title(url, vid)
    title = (title or f"Video {vid}").strip()
    transcript = ""
    try:
        transcript = _yt_transcript(vid) or ""
    except Exception:
        transcript = ""
    work = DATA_DIR / "video_build" / f"{vid}-{uuid.uuid4().hex[:10]}"
    work.mkdir(parents=True, exist_ok=True)
    notes, via = "", ""
    video_file = _download_video(url, work)
    if video_file is not None:
        try:
            notes, via = describe_video_native(video_file, transcript)
        except Exception:
            notes, via = "", ""
    if not notes:
        frames: list[Path] = []
        try:
            frames = extract_frames(url, work)
        except Exception:
            frames = []
        frame_notes = []
        for frame in frames[:4]:
            note = describe_frame(frame)
            if note:
                frame_notes.append(note)
        if frame_notes:
            notes = "\n---\n".join(frame_notes)
            via = "frames"
    facts_added = 0
    if notes:
        chunks = [notes[i:i + 1200] for i in range(0, len(notes), 1200)][:4]
        for i, chunk in enumerate(chunks, 1):
            facts_added += memory.remember(f"Video lesson — {title} [{i}]: {chunk}",
                                          source=url, topic="video-lesson") > 0
        facts_added += memory.remember(f"Video lesson summary — {title}: {notes[:500]}",
                                      source=url, topic="video-lesson") > 0
    if transcript and not notes:
        facts_added += memory.remember(f"Video lesson (captions) — {title}: {transcript[:1200]}",
                                      source=url, topic="video-lesson") > 0
        via = via or "captions"
    via = via or ("captions" if transcript or learned.get("transcript") else "metadata")
    coverage = {"frames": "Sampled frames", "captions": "Captions", "metadata": "Metadata only"}.get(via, "Video analysis")
    total = int(learned.get("facts") or 0) + facts_added
    return {"ok": True, "title": title, "via": via, "coverage": coverage,
            "facts": total, "detail": f"{coverage}: {total} new notes saved.",
            "path": "", "partial": via == "metadata"}


def explain_video(memory, url: str, question: str = "") -> str:
    """Watch a YouTube video or Short, save notes, and explain it directly."""
    from .learning import youtube_video_id

    vid = youtube_video_id(url or "")
    if not vid:
        return "That doesn't look like a YouTube video or Shorts link, Boss."
    result = watch_and_learn(memory, url)
    if not result.get("ok"):
        return f"I couldn't watch that video yet, Boss: {result.get('detail', 'unavailable')}"
    title = result.get("title") or f"Video {vid}"
    coverage = result.get("coverage") or "Metadata only"
    notes = memory.facts_by_source(url) if hasattr(memory, "facts_by_source") else []
    if not notes and hasattr(memory, "recall"):
        notes = memory.recall(title, limit=6)
    excerpts = "\n".join(f"- {item.get('text', '')}" for item in notes[:6] if item.get("text"))
    if excerpts:
        try:
            prompt = (
                f"Video title: {title}\nCoverage: {coverage}\nUser request: {question or 'Explain this video clearly.'}\n\n"
                f"NOTES FROM THE VIDEO:\n{excerpts[:4500]}\n\n"
                "Explain what this YouTube video or Short covers clearly and conversationally, using only the notes above."
            )
            res = call_brain(prompt, purpose="chat", text_only=True)
            content = (res.get("content") or "").strip()
            if content:
                return f"{content}\n\n({coverage} · saved to memory for {title})"
        except Exception:
            pass
        return f"Here's what I got from {title} ({coverage}):\n{excerpts[:1800]}"
    return f"I opened {title} ({coverage}), but couldn't pull captions or frames without a vision key or transcript."


def _extract_html(text: str) -> str:
    m = re.search(r"```html\s*(.*?)```", text or "", re.S | re.I)
    if m:
        return m.group(1).strip()
    m = re.search(r"(<!DOCTYPE html.*)</html>\s*$", text or "", re.S | re.I)
    if m:
        return m.group(1).strip()
    return ""


def generate_site_html(title: str, context_text: str, design_notes: str = "") -> str:
    """Ask the brain router for one complete original HTML page."""
    prompt = (
        f"Build a complete, original, responsive one-page website as a single "
        f"HTML file with inline CSS and JS. Title: {title}\n\n"
        f"DESIGN NOTES FROM VIDEO FRAMES:\n{design_notes or '(none)'}\n\n"
        f"SOURCE MATERIAL (write original copy inspired by these topics; do "
        f"not copy text verbatim):\n{(context_text or '')[:6000]}\n\n"
        "Output ONLY one ```html code block with the full page "
        "(<!DOCTYPE html> ... </html>): hero, features/about, a grid section, "
        "benefits or testimonials, call-to-action and footer. Modern clean "
        "design, semantic HTML, mobile-friendly, no external images "
        "(CSS gradients/shapes instead), labelled controls."
    )
    res = call_brain(prompt, purpose="complex", system="You are ZENO, Boss's web builder. "
                                   "Output only the requested HTML code block.")
    return _extract_html(str(res.get("content") or ""))


def _template_fallback(title: str, memory) -> dict:
    from .commerce2 import forge_site

    facts = [r["text"] for r in memory.recall(title, limit=8)] if memory else []
    return forge_site(title, facts)


def _video_title(url: str, vid: str) -> str:
    """Best-effort video title: page scrape first, yt-dlp info second."""
    try:
        from .learning import _yt_video_meta

        title, _ = _yt_video_meta(vid)
        if title:
            return title
    except Exception:
        pass
    ytdlp = shutil.which("yt-dlp")
    if ytdlp:
        try:
            import json as _json

            pr = subprocess.run([ytdlp, "-j", "--skip-download", "--no-playlist", url],
                                capture_output=True, text=True, timeout=90,
                                **hidden_subprocess_kwargs())
            for line in (pr.stdout or "").splitlines():
                try:
                    info = _json.loads(line)
                except Exception:
                    continue
                if info.get("title"):
                    return str(info["title"])[:200]
        except Exception:
            pass
    try:
        import yt_dlp  # type: ignore

        with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "noplaylist": True, "skip_download": True}) as ydl:
            info = ydl.extract_info(url, download=False) or {}
            if info.get("title"):
                return str(info["title"])[:200]
    except Exception:
        pass
    return ""


def watch_and_build(memory, url: str) -> dict:
    """Learn a YouTube video, read its design from frames, build the site."""
    from .learning import _yt_transcript, _yt_video_meta, learn_youtube_video, youtube_video_id

    vid = youtube_video_id(url or "")
    if not vid:
        return {"ok": False, "detail": "not a recognisable YouTube URL", "path": ""}
    try:
        learned = learn_youtube_video(memory, url)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "detail": str(e)[:200], "path": ""}
    title = _video_title(url, vid)
    title = (title or learned.get("title") or f"Video {vid}").strip()
    transcript = ""
    try:
        transcript = _yt_transcript(vid) or ""
    except Exception:
        transcript = ""
    work = DATA_DIR / "video_build" / f"{vid}-{uuid.uuid4().hex[:10]}"
    try:
        frames = extract_frames(url, work)
    except Exception:
        frames = []
    notes = []
    for frame in frames[:4]:
        note = describe_frame(frame)
        if note:
            notes.append(note)
    design_notes = "\n---\n".join(notes)
    html = ""
    try:
        html = generate_site_html(title, transcript or title, design_notes)
    except Exception:
        html = ""
    if html and "<html" in html.lower():
        site_dir = _unique_site_dir(title)
        index = site_dir / "index.html"
        index.write_text(html, encoding="utf-8")
        return {"ok": True, "path": str(index), "url": index.as_uri(),
                "via": "llm", "title": title, "frames": len(frames),
                "facts": int(learned.get("facts") or 0),
                "detail": f"built from {len(frames)} frame(s), {len(notes)} design read(s)"}
    forged = _template_fallback(title, memory)
    index = str(forged.get("path") or "")
    return {"ok": bool(index and Path(index).is_file()), "path": index,
            "url": Path(index).resolve().as_uri() if index else "",
            "via": "template", "title": title, "frames": len(frames),
            "facts": int(learned.get("facts") or 0),
            "detail": "AI generation unavailable — template page forged from video facts"}


def build_website(topic: str, memory=None) -> dict:
    """Generate an HTML draft or fall back to the local template."""
    title = (topic or "").strip()
    if not title:
        return {"ok": False, "detail": "no website topic given", "path": ""}
    index = _unique_site_dir(title) / "index.html"
    facts = ""
    if memory:
        try:
            facts = " ".join(r2["text"] for r2 in memory.recall(title, limit=8))
        except Exception:
            facts = ""
    html = ""
    try:
        html = generate_site_html(title, facts or title)
    except Exception:
        html = ""
    if html and "<html" in html.lower():
        index.write_text(html, encoding="utf-8")
        return {"ok": True, "path": str(index), "url": index.as_uri(),
                "via": "llm", "title": title,
                "detail": "Generated an HTML draft"}
    forged = _template_fallback(title, memory)
    forged_path = str(forged.get("path") or "")
    return {"ok": bool(forged_path), "path": forged_path,
            "url": Path(forged_path).as_uri() if forged_path else "",
            "via": "template", "title": title,
            "detail": "template page forged from stored facts"}


def _run_job(job_id: str, kind: str, fn, brain, memory) -> None:
    try:
        result = fn()
    except Exception as error:
        result = {"ok": False, "detail": str(error)[:250]}
    ok = bool(result.get("ok"))
    detail = mask_secrets(str(result.get("detail") or ("Completed." if ok else "Failed.")))
    preview_opened = False
    if ok and result.get("path"):
        from .workstation import open_url

        path = Path(result["path"])
        if path.is_file():
            try:
                preview_opened = bool(open_url(path.resolve().as_uri()).get("ok"))
            except (OSError, RuntimeError, ValueError):
                preview_opened = False
            detail += " Preview opened." if preview_opened else " Preview did not open. Open the saved file directly."
        else:
            ok = False
            detail = "The reported output file is missing."
    partial = (result.get("via") == "template" or result.get("partial")
               or (bool(result.get("path")) and not preview_opened))
    status = ("partial" if partial else "done") if ok else "failed"
    try:
        memory.audit("video_build", status, f"{kind} {job_id}: {detail[:200]}")
    except Exception:
        pass
    with _jobs_lock:
        _jobs[job_id].update(status=status, detail=detail, path=str(result.get("path") or ""),
                             preview_opened=preview_opened, via=result.get("via", ""),
                             finished_at=time.time())
    if getattr(brain, "voice_on", False) is True:
        from .ears import _speak_reply

        _speak_reply(brain, detail)


def _start_job(kind: str, title: str, fn, brain, memory) -> str:
    job_id = uuid.uuid4().hex[:12]
    with _jobs_lock:
        if len(_jobs) >= 50:
            old = next((key for key, job in _jobs.items() if job["status"] != "running"), None)
            if old:
                del _jobs[old]
        _jobs[job_id] = {"id": job_id, "status": "running", "kind": kind, "title": mask_secrets(title),
                         "detail": "Working.", "started_at": time.time()}
    threading.Thread(target=_run_job, args=(job_id, kind, fn, brain, memory),
                     daemon=True, name=f"zeno-{kind}-{job_id}").start()
    return job_id


def start_watch_and_learn(brain, memory, url: str) -> str:
    return _start_job("watch-and-learn", url, lambda: watch_and_learn(memory, url), brain, memory)


def start_watch_and_build(brain, memory, url: str) -> str:
    return _start_job("watch-and-build", url, lambda: watch_and_build(memory, url), brain, memory)


def start_build_website(brain, memory, topic: str) -> str:
    return _start_job("build-website", topic, lambda: build_website(topic, memory), brain, memory)
