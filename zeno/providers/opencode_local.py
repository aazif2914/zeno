"""Local OpenCode transport: spawn/reuse `opencode serve`, free-model ladder.

Original implementation: probes the configured localhost URL, starts the
server if needed, creates a session, prompts, polls for the reply.
"""
from __future__ import annotations

import shutil
import subprocess
import time
from urllib.parse import urlparse

import requests

from ..config import hidden_subprocess_kwargs
from ..persona import frame_for_service, is_persona_leak
from .base import request_timeout, cleanup_timeout, ProviderError, finish, is_free_limit_text

TIMEOUT = 90


def _port_of(url: str) -> int:
    try:
        return urlparse(url).port or 4099
    except Exception:
        return 4099


def _find_opencode_exe() -> str:
    found = shutil.which("opencode")
    if found:
        return found
    # User-local CLI installed by first-setup (data/tools/opencode/).
    from ..opencode_setup import extracted_cli_path
    tools_bin = extracted_cli_path()
    return str(tools_bin) if tools_bin.exists() else ""


def ensure_server(base_url: str) -> str:
    base = (base_url or "http://127.0.0.1:4099").rstrip("/")
    try:
        r = requests.get(f"{base}/global/health", timeout=request_timeout(3))
        if r.status_code < 400:
            return base
    except Exception:
        pass
    request_timeout(1)
    exe = _find_opencode_exe()
    if not exe:
        raise ProviderError("unavailable", "opencode CLI not on PATH and no server running")
    subprocess.Popen(
        [exe, "serve", "--hostname", "127.0.0.1", "--port", str(_port_of(base))],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **hidden_subprocess_kwargs())
    for _ in range(20):
        time.sleep(request_timeout(0.75))
        try:
            r = requests.get(f"{base}/global/health", timeout=request_timeout(3))
            if r.status_code < 400:
                return base
        except Exception:
            continue
    raise ProviderError("unavailable", f"local opencode serve did not come up on {base}")


def _prompt_once(base: str, model_id: str, framed: str, deadline: float, *, proposing=False) -> str:
    headers = {"x-opencode-directory": "."}
    # Zeno dispatches desktop tools after review. Disable the session's own tools.
    session = {"model": {"providerID": "opencode", "id": model_id}}
    if proposing:
        session["permission"] = [{"permission": "*", "pattern": "*", "action": "deny"}]
    r = requests.post(f"{base}/session",
                      json=session,
                      headers=headers, timeout=request_timeout(25, 12))
    if r.status_code >= 400:
        # Older/newer API variant: /api/session
        r = requests.post(f"{base}/api/session",
                          json=session,
                          headers=headers, timeout=request_timeout(25, 12))
    r.raise_for_status()
    sid = ((r.json() or {}).get("data") or r.json() or {}).get("id")
    if not sid:
        raise ProviderError("bad_reply", "local session: no id")
    prefix = "/api" if "/api/session" in (r.url or "") else ""
    try:
        pr = requests.post(f"{base}{prefix}/session/{sid}/message",
                           json={"parts": [{"type": "text", "text": framed}]},
                           headers=headers, timeout=request_timeout(25, 12))
        if pr.status_code >= 400:
            pr = requests.post(f"{base}{prefix}/session/{sid}/prompt",
                               json={"text": framed}, headers=headers, timeout=request_timeout(25, 12))
        pr.raise_for_status()
        text = ""
        while time.time() < deadline:
            time.sleep(request_timeout(1.5))
            got = requests.get(f"{base}{prefix}/session/{sid}/message",
                               headers=headers, timeout=request_timeout(20, 5))
            if got.status_code >= 400:
                break
            payload_json = got.json()
            if isinstance(payload_json, dict):
                items = payload_json.get("data") or payload_json.get("messages") or []
            elif isinstance(payload_json, list):
                items = payload_json
            else:
                items = []
            for m in items if isinstance(items, list) else []:
                info = m.get("info") or m
                if info.get("role") == "assistant":
                    for part in (info.get("parts") or m.get("parts") or m.get("content") or []):
                        if isinstance(part, dict) and part.get("type") == "text" and part.get("text"):
                            text = part["text"]
            if text:
                break
        return text
    finally:
        try:
            requests.delete(f"{base}{prefix}/session/{sid}", headers=headers, timeout=cleanup_timeout(10))
        except Exception:
            pass


def call_local(prompt: str, system: str | None, models: list[str],
               base_url: str, tools=None) -> dict:
    base = ensure_server(base_url)
    from ..tool_bridge import proposal_prompt, proposal_result
    from .base import report_model
    framed, allowed = proposal_prompt(frame_for_service(system, prompt), tools)
    last_err = ""
    tried = 0
    for model_id in models:
        tried += 1
        try:
            report_model(model_id)
            text = _prompt_once(base, model_id, framed, time.time() + TIMEOUT, proposing=bool(allowed))
        except Exception as e:  # noqa: BLE001
            last_err = str(e)
            if is_free_limit_text(last_err):
                continue
            continue
        if text and not tools and is_persona_leak(text):
            last_err = f"persona leak on {model_id}: {text[:120]}"
            continue
        if text:
            return proposal_result(finish(text, model_id, "local-serve"), allowed)
        last_err = f"{model_id} returned empty"
    kind = "free_limit" if is_free_limit_text(last_err) and tried >= 3 else "unavailable"
    raise ProviderError(kind, f"local ladder exhausted after {tried}: {last_err}")
