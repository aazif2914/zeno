"""Screen awareness: screenshot -> vision (service/Gemini/Claude) or local OCR.

Order: OpenCode service vision (keyless, multimodal session attachment)
-> filled direct key with vision (gemini/claude/openai) -> local OCR
(PaddleOCR if installed, else pytesseract) -> honest "I cannot read that" abstention.
Screenshots are processed in memory and not kept on disk by default.
"""
from __future__ import annotations

import base64
import hashlib
import io
import os
import shutil
import threading
import time

from .config import load_settings, resolve_key
from .providers.base import ProviderError
from .providers.direct import call_direct
from .providers.opencode_service import call_service

_last_capture: dict = {"hash": "", "at": 0.0, "ocr": ""}


def grab_png() -> bytes:
    """Capture the primary screen as PNG bytes (Pillow). Raises if unavailable."""
    from PIL import ImageGrab  # deferred: core dep, but keep import errors clear

    img = ImageGrab.grab()
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def screen_hash(png: bytes) -> str:
    return hashlib.sha256(png).hexdigest()[:16]


def changed_since_last(png: bytes) -> bool:
    return screen_hash(png) != _last_capture["hash"]


_PADDLE_ENGINE = None
_PADDLE_OK: bool | None = None


def _get_paddle_ocr():
    """Lazily create and cache an optional PaddleOCR reader (CPU, quiet)."""
    global _PADDLE_ENGINE, _PADDLE_OK
    if _PADDLE_OK is False:
        return None
    if _PADDLE_ENGINE is not None:
        return _PADDLE_ENGINE
    try:
        from paddleocr import PaddleOCR  # optional dep — never bundled in EXE
        try:
            _PADDLE_ENGINE = PaddleOCR(use_angle_cls=True, lang="en", show_log=False)
        except TypeError:
            # PaddleOCR v3 removed show_log / renamed use_angle_cls
            _PADDLE_ENGINE = PaddleOCR(lang="en")
        _PADDLE_OK = True
        return _PADDLE_ENGINE
    except Exception:
        _PADDLE_OK = False
        return None


def _extract_paddle_lines(result) -> list[str]:
    """Extract ordered text lines from either PaddleOCR v2 or v3 result objects."""
    lines: list[str] = []
    if not result:
        return lines
    for page in result:
        if not page:
            continue
        if isinstance(page, dict):
            rec = page.get("rec_texts") or []
            for text in rec:
                s = str(text or "").strip()
                if s:
                    lines.append(s)
            continue
        for item in page:
            try:
                # v2 format: [box, (text, confidence)]
                if isinstance(item, (list, tuple)) and len(item) >= 2:
                    payload = item[1]
                    text = payload[0] if isinstance(payload, (list, tuple)) else payload
                    s = str(text or "").strip()
                    if s:
                        lines.append(s)
            except Exception:
                continue
    return lines


def _paddle_ocr_text(png: bytes) -> str:
    """Run optional PaddleOCR on PNG bytes in memory; returns '' if unavailable."""
    engine = _get_paddle_ocr()
    if engine is None:
        return ""
    try:
        import numpy as np
        from PIL import Image

        arr = np.array(Image.open(io.BytesIO(png)).convert("RGB"))
        if hasattr(engine, "ocr"):
            try:
                raw = engine.ocr(arr, cls=True)
            except TypeError:
                raw = engine.ocr(arr)
        elif hasattr(engine, "predict"):
            raw = engine.predict(arr)
        else:
            return ""
        return "\n".join(_extract_paddle_lines(raw)).strip()
    except Exception:
        return ""


def _tesseract_ocr_text(png: bytes) -> str:
    try:
        import pytesseract  # optional dep
        from PIL import Image
    except Exception:
        return ""
    try:
        _ensure_tesseract_cmd(pytesseract)
        return pytesseract.image_to_string(Image.open(io.BytesIO(png))).strip()
    except Exception:
        return ""


def ocr_text(png: bytes) -> str:
    """Extract text from PNG bytes using PaddleOCR if installed, else Tesseract."""
    text = _paddle_ocr_text(png)
    if text:
        return text
    return _tesseract_ocr_text(png)


_OCR_OK: bool | None = None


def _ensure_tesseract_cmd(pytesseract_module=None) -> bool:
    """Point pytesseract at the tesseract binary (PATH or Program Files)."""
    if pytesseract_module is None:
        try:
            import pytesseract as pytesseract_module  # type: ignore
        except Exception:
            return False
    try:
        if getattr(pytesseract_module.pytesseract, "_zeno_cmd_checked", False):
            return bool(shutil.which("tesseract") or
                        pytesseract_module.pytesseract.tesseract_cmd)
        pytesseract_module.pytesseract._zeno_cmd_checked = True
        if shutil.which("tesseract"):
            return True
        for env in ("ProgramFiles", "ProgramFiles(x86)"):
            root = os.environ.get(env)
            if root:
                cand = os.path.join(root, "Tesseract-OCR", "tesseract.exe")
                if os.path.exists(cand):
                    pytesseract_module.pytesseract.tesseract_cmd = cand
                    return True
    except Exception:
        return False
    return False


def ocr_engine() -> str:
    """Return the active local OCR backend: 'paddleocr', 'tesseract', or ''."""
    global _OCR_OK
    try:
        import importlib.util

        if _PADDLE_OK is not False and importlib.util.find_spec("paddleocr") is not None:
            return "paddleocr"
    except Exception:
        pass
    if _OCR_OK is None:
        try:
            import pytesseract  # noqa: F401

            _OCR_OK = bool(_ensure_tesseract_cmd(pytesseract)
                           and pytesseract.get_tesseract_version())
        except Exception:
            _OCR_OK = False
    return "tesseract" if _OCR_OK else ""


def ocr_available() -> bool:
    """True when PaddleOCR or pytesseract + tesseract binary are usable locally."""
    return bool(ocr_engine())


def active_window_title() -> str:
    """Foreground window title on Windows ('' elsewhere/on failure)."""
    if os.name != "nt":
        return ""
    try:
        import ctypes

        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return ""
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        return buf.value.strip()
    except Exception:
        return ""


def describe_screen(question: str = "Describe anything important or actionable visible on this screen.",
                    memory=None, prefer_gpu: bool = False) -> dict:
    """Return {text, via, ocr, sources}. Never invents: falls back to OCR text."""
    png = grab_png()
    ocr = ocr_text(png)
    _last_capture.update(hash=screen_hash(png), at=time.time(), ocr=ocr)
    from .config import companion_settings, primary_gpu_configured, interaction_settings

    b64 = base64.b64encode(_vision_png(png)).decode()
    prompt = (
        f"{question} Answer ONLY from what is visibly on screen. "
        "If text is illegible or absent, say so. Quote visible text where relevant."
    )
    if (not companion_settings()["cloud_vision"] or interaction_settings().get("local_only")
            or load_settings().get("zeno_mode") == "local"):
        # Local Ollama vision stays 100% on 127.0.0.1:11434 — safe even with cloud_vision off!
        try:
            from .providers.ollama import call_ollama_vision
            lv = _screen_attempt("ollama-local",lambda: call_ollama_vision(prompt,b64))
            if lv.get("content"):
                return {"text": lv["content"], "via": lv.get("via", "ollama-vision"), "ocr": ocr,
                        "sources": [{"text": ocr[:2000] or lv["content"][:2000], "source": "screen-local"}]}
        except ProviderError:
            pass
        return {"text": (f"Screen text:\n{ocr[:4000]}" if ocr else
                         "Local OCR did not find readable text. Cloud screen analysis is off."),
                "via": "ocr" if ocr else "abstain", "ocr": ocr,
                "sources": [{"text": ocr, "source": "screen-ocr"}] if ocr else []}
    errors = []
    from .providers.direct import probe_gpu_endpoint
    order = []
    if prefer_gpu and load_settings().get("zeno_mode") not in ("instant","local"):
        for slot in ("gpu_primary", "gpu_worker"):
            h = probe_gpu_endpoint(slot)
            if h.get("ok") and h.get("mode") == "llm" and h.get("vision"):
                order.append(slot)
    elif interaction_settings().get("prefer_colab") and not primary_gpu_configured() and resolve_key("custom"):
        order.append("custom")
    if resolve_key("gemini"):
        order.append("gemini")
    for slot in order:
        try:
            res = _screen_attempt(slot, lambda: call_direct(slot, prompt, None, image_b64=b64))
            if res.get("content"):
                return {"text":res["content"], "via":res.get("via", slot), "ocr":ocr,
                        "sources":[{"text":ocr[:2000] or res["content"][:2000], "source":slot}]}
        except ProviderError:
            errors.append(slot + ": unavailable")
    # 1) keyless service vision
    no_image_markers = ("no_image", "no image is attached", "no screenshot is attached",
                        "i don't see an image", "i cannot see any image")
    try:
        res = _screen_attempt("opencode-desktop",lambda: call_service(
            prompt, None, load_settings().get("default_model") or "",image_b64=b64))
        content = res.get("content") or ""
        if content and not any(mk in content.lower() for mk in no_image_markers):
            return {"text": content, "via": res.get("via"), "ocr": ocr,
                    "sources": [{"text": ocr[:2000] or content[:2000],
                                   "source": "screen"}]}
        errors.append(f"service-vision: no image seen ({content[:80]})")
    except ProviderError as e:
        errors.append(f"service-vision: {e}")
    # 2) filled vision-capable direct keys
    for p in ("claude", "openai"):
        if resolve_key(p):
            try:
                res = _screen_attempt(p, lambda: call_direct(p, prompt, None, image_b64=b64))
                if res.get("content"):
                    return {"text": res["content"], "via": res.get("via"), "ocr": ocr,
                            "sources": [{"text": ocr[:2000] or res["content"][:2000],
                                           "source": "screen"}]}
            except ProviderError as e:
                errors.append(f"{p}: {e}")
    # 2.5) Local Ollama vision model (e.g. moondream / qwen2.5vl:3b) if installed
    try:
        from .providers.ollama import call_ollama_vision
        lv = _screen_attempt("ollama-local",lambda: call_ollama_vision(prompt,b64))
        if lv.get("content"):
            return {"text": lv["content"], "via": lv.get("via", "ollama-vision"), "ocr": ocr,
                    "sources": [{"text": ocr[:2000] or lv["content"][:2000], "source": "screen-local"}]}
    except ProviderError as e:
        errors.append(f"ollama-vision: {e}")
    # 3) OCR-only grounded mode
    if ocr:
        return {"text": f"I can read this text on screen, Boss:\n{ocr[:4000]}",
                "via": "ocr", "ocr": ocr,
                "sources": [{"text": ocr, "source": "screen-ocr"}]}
    return {"text": "I looked at the screen, Boss, but I cannot read it reliably "
                    "and no vision model is available. Fill a Gemini key in the "
                    "Keys Hub (free via AI Studio) or keep the desktop app open.",
            "via": "abstain", "ocr": "", "sources": []}


def _screen_attempt(route, call):
    from .providers import outcomes, router
    token = outcomes.current.set(outcomes.Request("vision",outcomes.Policy()))
    try:
        return router._try(route,call,reason="Screen vision")
    finally:
        outcomes.current.reset(token)


def _vision_png(png: bytes, max_width: int = 1280) -> bytes:
    """Downscale a screenshot for vision calls (faster upload + inference)."""
    try:
        from PIL import Image

        img = Image.open(io.BytesIO(png))
        if img.width <= max_width:
            return png
        img = img.resize((max_width, max(1, int(img.height * max_width / img.width))))
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()
    except Exception:
        return png


# ── Screen watch: Brahma-style "process screen" awareness, original code ────
# Background loop: watches for significant frame/window changes and keeps a
# short, fresh textual summary ("what is on screen now") that voice/chat can
# answer from instantly. OCR locally when Tesseract is installed; otherwise
# a throttled vision describe when the active window changes. Screenshots
# are processed in memory only — nothing is written to disk.

_watch: dict = {"thread": None, "stop": None, "last_text": "", "last_at": 0.0,
                "last_title": "", "via": "", "error": ""}
_WATCH_INTERVAL_S = 8.0
_WATCH_MIN_GAP_S = 30.0
_WATCH_DIFF_THRESHOLD = 0.015


def _grab_small():
    from PIL import ImageGrab

    return ImageGrab.grab().convert("L").resize((160, 90))


def _frame_diff(a, b) -> float:
    from PIL import ImageChops

    hist = ImageChops.difference(a, b).histogram()
    total = sum(i * v for i, v in enumerate(hist))
    return total / float(160 * 90 * 255)


def _watch_loop() -> None:
    from .config import companion_settings

    stop = _watch["stop"]
    def allowed():
        return not stop.is_set() and companion_settings().get("screen_watch") is True

    prev = None
    last_describe = 0.0
    last_title = ""
    while not stop.wait(_WATCH_INTERVAL_S):
        try:
            if not allowed():
                break
            small = _grab_small()
            title = active_window_title()
            if prev is None:
                prev = small
                last_title = title
                continue
            diff = _frame_diff(prev, small)
            prev = small
            changed = diff > _WATCH_DIFF_THRESHOLD or title != last_title
            if not changed:
                continue
            now = time.time()
            if now - last_describe < _WATCH_MIN_GAP_S:
                continue
            text, via = "", ""
            if ocr_available():
                if not allowed():
                    break
                text = ocr_text(grab_png())
                via = "ocr-watch" if text else ""
            if not allowed():
                break
            if not text and title != last_title and companion_settings()["cloud_vision"]:
                scr = describe_screen(
                    "Describe briefly what the user is doing on this screen "
                    "in one or two sentences.")
                text = scr.get("text") or ""
                via = str(scr.get("via") or "vision")
            if text and allowed():
                _watch.update(last_text=" ".join(text.split())[:400],
                              last_at=now, last_title=title, via=via, error="")
                if via == "ocr-watch":
                    _last_capture.update(ocr=text[:2000])
            last_describe = now
            last_title = title
        except Exception as e:  # noqa: BLE001 - watch must never crash the app
            _watch["error"] = str(e)[:200]


def start_watch() -> dict:
    from .config import companion_settings

    if not companion_settings()["screen_watch"]:
        return watch_status()
    thread = _watch.get("thread")
    if thread is not None and thread.is_alive():
        return watch_status()
    stop = threading.Event()
    _watch["stop"] = stop
    thread = threading.Thread(target=_watch_loop, daemon=True, name="zeno-screen-watch")
    _watch["thread"] = thread
    thread.start()
    return watch_status()


def stop_watch() -> dict:
    stop = _watch.get("stop")
    if stop is not None:
        stop.set()
    thread = _watch.get("thread")
    if thread is not None and thread.is_alive():
        thread.join(timeout=2.0)
    return watch_status()


def watch_status() -> dict:
    thread = _watch.get("thread")
    return {"watching": bool(thread is not None and thread.is_alive()),
            "ocr_available": ocr_available(),
            "ocr_engine": ocr_engine(),
            "last_text": _watch.get("last_text") or "",
            "last_at": _watch.get("last_at") or 0.0,
            "last_title": _watch.get("last_title") or active_window_title(),
            "via": _watch.get("via") or "",
            "error": _watch.get("error") or ""}


def recent_screen_text(max_age_s: float = 180.0) -> str:
    at = float(_watch.get("last_at") or 0.0)
    if at and (time.time() - at) <= max_age_s:
        return str(_watch.get("last_text") or "")
    return ""
