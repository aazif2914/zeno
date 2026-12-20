"""OpenCode desktop-app service transport (original implementation).

Discovers the running desktop service through its bundled CLI
(`opencode-cli.exe api get /api/info`), authenticates with the local
service password file, then uses stateless generation for text and the
session API for attachments. Keyless: no API key needed.
"""
from __future__ import annotations

import base64
import glob
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import requests

from ..config import hidden_subprocess_kwargs
from ..persona import frame_for_service, is_persona_leak
from .base import request_timeout, cleanup_timeout, ProviderError, finish, is_free_limit_text

TIMEOUT = 90
_MODEL_CACHE: dict = {"at": 0.0, "models": []}


def list_models(refresh: bool = False) -> list[str]:
    """Models exposed by the OpenCode desktop app, as provider/model ids."""
    now = time.time()
    if not refresh and _MODEL_CACHE["models"] and now - _MODEL_CACHE["at"] < 120:
        return list(_MODEL_CACHE["models"])
    cli = find_desktop_cli()
    if not cli:
        return []
    try:
        out = subprocess.run([cli, "models"], capture_output=True, text=True,
                             timeout=40, **hidden_subprocess_kwargs())
        models = sorted({line.strip() for line in (out.stdout or "").splitlines()
                         if "/" in line.strip() and " " not in line.strip()},
                        key=lambda m: (m.split("/", 1)[0], m))
    except Exception:
        models = []
    if models:
        _MODEL_CACHE.update({"at": now, "models": models})
    return models


def split_model_id(model_id: str) -> tuple[str, str]:
    """'conduit/gpt-5.5' -> ('conduit', 'gpt-5.5'); bare ids keep opencode."""
    value = (model_id or "").strip()
    if "/" in value:
        provider, name = value.split("/", 1)
        if provider and name:
            return provider, name
    return "opencode", value


def find_desktop_cli() -> str:
    exe = "opencode-cli.exe" if sys.platform == "win32" else "opencode-cli"
    bases = []
    if os.environ.get("APPDATA"):
        bases.append(Path(os.environ["APPDATA"]) / "ai.opencode.desktop" / "cli")
    bases.append(Path.home() / ".local" / "share" / "opencode" / "cli")
    for b in bases:
        if b.is_dir():
            hits = sorted(Path(p) / exe for p in glob.glob(str(b / "*"))
                          if (Path(p) / exe).exists())
            if hits:
                return str(hits[-1])
    return shutil.which("opencode") or ""


def discover_service_url() -> str:
    cli = find_desktop_cli()
    if not cli:
        return ""
    try:
        out = subprocess.run([cli, "api", "get", "/api/info"],
                             capture_output=True, text=True, timeout=request_timeout(20, 5),
                             **hidden_subprocess_kwargs())
        data = json.loads(out.stdout or "{}")
        inner = data.get("data") if isinstance(data, dict) else None
        for src in (inner or {}, data if isinstance(data, dict) else {}):
            if src.get("url"):
                return str(src["url"]).rstrip("/")
            urls = src.get("urls") or []
            if urls:
                return str(urls[0]).rstrip("/")
        return ""
    except Exception:
        return ""


def service_auth():
    """Basic auth from ~/.config/opencode/service.json (never exposed)."""
    candidates = [
        Path.home() / ".config" / "opencode" / "service.json",
        Path(os.environ.get("APPDATA", "")) / "opencode" / "service.json",
    ]
    for path in candidates:
        try:
            if path.exists():
                data = json.loads(path.read_text(encoding="utf-8"))
                for key in ("password", "serverPassword", "authPassword", "token"):
                    if data.get(key):
                        return ("opencode", str(data[key]))
        except Exception:
            continue
    return None


def _headers(extra: dict | None = None) -> dict:
    h = {"x-opencode-directory": str(Path(__file__).resolve().parents[2])}
    if extra:
        h.update(extra)
    return h


def _session_call(base: str, auth, prompt: str, model_id: str,
                  image_b64: str | None = None, deadline: float | None = None,
                  video_b64: str | None = None, video_mime: str = "video/mp4") -> str:
    deadline = deadline or (time.time() + TIMEOUT)
    create_body: dict = {}
    if model_id:
        provider_id, bare_id = split_model_id(model_id)
        create_body = {"model": {"providerID": provider_id, "id": bare_id}}
    r = requests.post(f"{base}/api/session", auth=auth, headers=_headers(),
                      json=create_body, timeout=request_timeout(25, 12))
    r.raise_for_status()
    sid = ((r.json() or {}).get("data") or {}).get("id") or (r.json() or {}).get("id")
    if not sid:
        raise ProviderError("bad_reply", "service session: no id returned")
    try:
        files = []
        if image_b64:
            files.append({"uri": "data:image/png;base64," + image_b64})
        if video_b64:
            files.append({"uri": f"data:{video_mime};base64," + video_b64})
        if files:
            # Desktop service schema: top-level text + files[{uri}] (data URL).
            # (Verified live: attachments/parts shapes are silently dropped.)
            payload = {"text": prompt, "files": files}
        else:
            payload = {"text": prompt}
        r = requests.post(f"{base}/api/session/{sid}/prompt", auth=auth,
                          headers=_headers(), json=payload, timeout=request_timeout(25, 12))
        r.raise_for_status()
        text = ""
        while time.time() < deadline:
            time.sleep(request_timeout(1.5))
            msgs = requests.get(f"{base}/api/session/{sid}/message", auth=auth,
                                headers=_headers(), timeout=request_timeout(20, 5)).json()
            if isinstance(msgs, dict):
                items = msgs.get("data") or msgs.get("messages") or []
            elif isinstance(msgs, list):
                items = msgs
            else:
                items = []
            for m in items:
                if m.get("type") == "assistant":
                    for part in (m.get("content") or []):
                        if part.get("type") == "text" and part.get("text"):
                            text = part["text"]
            done = any(m.get("type") == "idle" and m.get("outcome") == "succeeded"
                       for m in items if isinstance(m, dict))
            if text and done:
                break
        return text
    finally:
        try:
            requests.delete(f"{base}/api/session/{sid}", auth=auth,
                            headers=_headers(), timeout=cleanup_timeout(15))
        except Exception:
            pass


def _generate_call(base: str, auth, prompt: str, model_id: str,
                   timeout: float) -> str:
    provider, name = split_model_id(model_id)
    model = {"providerID": provider, "id": name} if name else None
    r = requests.post(f"{base}/api/experimental/generate/text", auth=auth,
                      headers=_headers(), timeout=request_timeout(timeout, 12),
                      json={"prompt": prompt, "model": model})
    if r.status_code >= 400:
        raise ProviderError(
            "free_limit" if is_free_limit_text(r.text) else "unavailable",
            f"service generate HTTP {r.status_code}: {r.text[:200]}")
    data = r.json() or {}
    return ((data.get("data") or {}).get("text") or data.get("text") or "").strip()


def call_service(prompt: str, system: str | None, model_id: str,
                 image_b64: str | None = None, tools=None,
                 video_b64: str | None = None, video_mime: str = "video/mp4",
                 deadline_s: float | None = None, *, allow_default: bool = True, text_only: bool = False) -> dict:
    base = discover_service_url()
    if not base:
        raise ProviderError("unavailable", "desktop service not discovered")
    auth = service_auth()
    from ..tool_bridge import proposal_prompt, proposal_result
    from .base import report_model
    framed, allowed = proposal_prompt(frame_for_service(system, prompt), tools)
    errors: list[str] = []
    if not image_b64 and not video_b64:
        models = (model_id, "") if model_id and allow_default else (model_id,)
        for candidate in models:
            try:
                report_model(candidate or "(service default)")
                text = _generate_call(base, auth, framed, candidate,
                                      timeout=min(deadline_s or 25, 25))
                if is_persona_leak(text):
                    raise ProviderError("persona_leak", "service generate returned another persona")
                if text:
                    return proposal_result(finish(text, candidate or "(service default)", "service-generate"), allowed)
                errors.append("generate returned empty")
            except (ProviderError, requests.RequestException, ValueError) as error:
                errors.append(f"{candidate or 'default'}: {error}")

    if text_only or allowed:
        # Proposals require text generation. Never hand these commands to a native agent session.
        raise ProviderError("unavailable", "No text generation route answered.")

    # Sessions support attachments and service versions without generation.
    if model_id:
        try:
            report_model(model_id)
            text = _session_call(
                base, auth, framed, model_id, image_b64=image_b64,
                video_b64=video_b64, video_mime=video_mime,
                deadline=(time.time() + deadline_s) if deadline_s else None)
            if text and not tools and is_persona_leak(text):
                raise ProviderError("persona_leak", f"session leak: {text[:120]}")
            if text:
                return proposal_result(finish(text, model_id, "service-session"), allowed)
            errors.append("session returned empty")
        except ProviderError as e:
            errors.append(str(e))
        except Exception as e:  # noqa: BLE001 - fall through to next transport
            errors.append(f"session: {e}")
    raise ProviderError("unavailable", "; ".join(errors) or "service unavailable")


__all__ = ["call_service", "discover_service_url", "find_desktop_cli",
           "list_models", "service_auth", "split_model_id"]
