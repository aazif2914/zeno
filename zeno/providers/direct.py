"""Direct API transports for filled keys, incl. proper Claude tool-calling.

OpenAI-compatible chat completions (OpenAI/Groq/DeepSeek/OpenRouter/
NVIDIA/OpenCode Console/custom), Anthropic Messages (with tools in/out),
and Google Gemini generateContent (text + vision).
"""
from __future__ import annotations

import requests
import time
import threading
from ..config import gpu_endpoint, GPU_SLOTS
from ..private_text import mask_secrets

from ..config import custom_endpoint, resolve_key
from .base import request_timeout, retry_after_seconds, ProviderError, finish

OPENAI_COMPAT = {
    "openai": ("https://api.openai.com/v1", "gpt-4o-mini"),
    "groq": ("https://api.groq.com/openai/v1", "llama-3.3-70b-versatile"),
    "deepseek": ("https://api.deepseek.com/v1", "deepseek-chat"),
    "openrouter": ("https://openrouter.ai/api/v1", "openai/gpt-4o-mini"),
    "nvidia": ("https://integrate.api.nvidia.com/v1", "meta/llama-3.1-8b-instruct"),
    "opencode": ("https://opencode.ai/zen/v1", "big-pickle"),
}
GEMINI_DEFAULT = "gemini-3.5-flash-lite"
CLAUDE_DEFAULT = "claude-sonnet-4-5"



_cache = {}
_breakers = {}
_locks = {slot: threading.RLock() for slot in GPU_SLOTS}


def clear_gpu_cache(slot):
    with _locks[slot]:
        _cache.pop(slot, None)
        _breakers.pop(slot, None)


def gpu_failure(slot):
    with _locks[slot]:
        _cache.pop(slot, None)
        _breakers[slot] = time.monotonic() + 60


def probe_gpu_endpoint(slot, *, refresh=False):
    if slot not in GPU_SLOTS:
        raise ValueError("Unknown GPU slot")
    with _locks[slot]:
        ep = gpu_endpoint(slot)
        base = ep["base_url"].rstrip("/")
        if not base or not ep["api_key"]:
            return {"ok": False, "error": "Set up the tunnel URL and key."}
        now = time.monotonic()
        if _breakers.get(slot, 0) > now:
            left = int(_breakers[slot] - now) + 1
            return {"ok": False, "retry_after": left,
                    "error": f"GPU temporarily unavailable. Retry in {left}s. If the notebook stopped, run it and pair again."}
        expiry, saved, report = _cache.get(slot, (0, None, {}))
        if not refresh and expiry > now and saved == ep:
            return dict(report)

        failure = "Unexpected GPU response. Check that this is a Zeno notebook endpoint."
        def get(route):
            nonlocal failure
            r = requests.get(base + route, headers={"Authorization": "Bearer " + ep["api_key"]},
                             timeout=(10, 10), allow_redirects=False)
            if r.status_code in (401, 403):
                failure = "GPU access denied. Pair again using a fresh notebook code."
            elif r.status_code == 429:
                failure = "GPU busy or rate limited. Other eligible providers can handle the next request."
            if r.status_code == 404 or r.status_code >= 500:
                gpu_failure(slot)
                failure = "GPU tunnel or server unavailable. Restart the notebook and pair again if the URL changed."
            if r.status_code != 200:
                raise ValueError("GPU probe failed")
            return r.json()

        try:
            health = get("/health")
            mode = health.get("mode")
            if mode not in ("llm", "media") or health.get("ok") is False:
                raise ValueError("Unknown GPU mode")
            model = health.get("model") or ep["model"]
            if mode == "llm":
                ids = [m["id"] for m in get("/models").get("data", [])
                       if isinstance(m, dict) and isinstance(m.get("id"), str) and m["id"].strip()]
                if not ids:
                    failure = "GPU online, no model loaded. Start a model in the notebook."
                    raise ValueError("No model")
                if model not in ids:
                    model = ids[0]
            report = dict(ok=True, mode=mode, model=mask_secrets(str(model))[:160],
                          tools=mode == "llm" and health.get("tools", True) is True,
                          vision=mode == "llm" and health.get("vision") is True,
                          capabilities=[x for x in ("t2v","i2v","lipsync") if x in (health.get("capabilities") or [])],
                          tier=mask_secrets(str(health.get("tier", "")))[:60],
                          queue_depth=int(health.get("queue_depth", 0)))
            for field in ("vram_gb","ram_gb"):
                if type(health.get(field)) in (float,int):
                    report[field] = health[field]
        except (requests.RequestException, ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
            if isinstance(exc, (requests.Timeout, requests.ConnectionError)):
                gpu_failure(slot)
                failure = "GPU unreachable. Check your network and notebook. Pair again if its URL changed."
            report = {"ok": False, "error": failure}
        report["checked_at"] = int(time.time())
        _cache[slot] = (time.monotonic()+60, ep, report)
        return dict(report)


def live_gpu(slot, image=False):
    health = probe_gpu_endpoint(slot)
    if not health.get("ok") or health.get("mode") != "llm" or (image and not health.get("vision")):
        raise ProviderError("unavailable", "GPU is offline or lacks the requested capability.")
    ep = gpu_endpoint(slot)
    return dict(ep, model=health["model"])


def _check_status(response, provider: str) -> None:
    status = response.status_code
    if status == 429:
        delay = retry_after_seconds(response.headers.get("Retry-After"))
        raise ProviderError("rate_limit", f"{provider} HTTP 429", retry_after_s=delay)
    if status >= 400:
        if status in (401, 403):
            kind = "auth"
        elif status in (404, 410):
            kind = "gone"
        else:
            kind = "unavailable"
        raise ProviderError(kind, f"{provider} HTTP {status}")


def _openai_compat(provider: str, prompt: str, system: str | None,
                   tools=None, image_b64: str | None = None) -> dict:
    key = resolve_key(provider)
    if not key:
        raise ProviderError("auth", f"no key filled for {provider} (Keys Hub)")
    if provider in GPU_SLOTS:
        ep = live_gpu(provider, bool(image_b64))
        base, model, key = ep["base_url"].rstrip("/"), ep["model"], ep["api_key"]
    elif provider == "custom":
        ep = custom_endpoint()
        base, model = (ep["base_url"] or "").rstrip("/"), ep["model"]
        if not base or not model:
            raise ProviderError("auth", "custom endpoint base_url/model not configured")
    else:
        base, model = OPENAI_COMPAT[provider]
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    content: object = prompt
    if image_b64:
        content = [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {
                "url": f"data:image/png;base64,{image_b64}"}},
        ]
    messages.append({"role": "user", "content": content})
    payload: dict = {"model": model, "messages": messages}
    if tools:
        payload["tools"] = [
            {"type": "function", "function": {
                "name": t["name"], "description": t.get("description", ""),
                "parameters": t.get("parameters") or {"type": "object", "properties": {}}}}
            for t in tools
        ]
    gpu = provider in GPU_SLOTS
    try:
        r = requests.post(f"{base}/chat/completions", headers={"Authorization": f"Bearer {key}"},
                          json=payload, timeout=(10, request_timeout(180)) if gpu else request_timeout(90, 15),
                          allow_redirects=False)
    except requests.Timeout as exc:
        if gpu:
            gpu_failure(provider)
        raise ProviderError("timeout", "Model request timed out.") from exc
    except requests.RequestException as exc:
        if gpu:
            gpu_failure(provider)
        raise ProviderError("unavailable", "Model connection failed.") from exc
    if gpu and (r.status_code == 404 or r.status_code >= 500):
        gpu_failure(provider)
    _check_status(r, provider)
    try:
        body = r.json() or {}
        msg = (body.get("choices") or [{}])[0].get("message") or {}
        if gpu and isinstance(body.get("model"), str) and body["model"].strip():
            model = body["model"].strip()
    except (ValueError, TypeError, AttributeError, KeyError) as exc:
        raise ProviderError("bad_reply", "Model sent an invalid reply.") from exc
    tool_calls = []
    for tc in msg.get("tool_calls") or []:
        fn = tc.get("function") or {}
        tool_calls.append({"id": tc.get("id", ""), "name": fn.get("name", ""),
                           "arguments": fn.get("arguments") or {}})
    return {"content": (msg.get("content") or "").strip(), "model": model,
            "via": f"direct-{provider}", "tool_calls": tool_calls}


def _claude(prompt: str, system: str | None, tools=None,
            image_b64: str | None = None) -> dict:
    key = resolve_key("claude")
    if not key:
        raise ProviderError("auth", "no key filled for claude (Keys Hub)")
    model = CLAUDE_DEFAULT
    content: object = prompt
    if image_b64:
        content = [
            {"type": "text", "text": prompt},
            {"type": "image", "source": {"type": "base64",
             "media_type": "image/png", "data": image_b64}},
        ]
    payload: dict = {"model": model, "max_tokens": 1024,
                     "messages": [{"role": "user", "content": content}]}
    if system:
        payload["system"] = system
    if tools:
        payload["tools"] = [
            {"name": t["name"], "description": t.get("description", ""),
             "input_schema": t.get("parameters") or {"type": "object", "properties": {}}}
            for t in tools
        ]
    r = requests.post(
        "https://api.anthropic.com/v1/messages",
        headers={"x-api-key": key, "anthropic-version": "2023-06-01",
                 "content-type": "application/json"},
        json=payload, timeout=request_timeout(90, 15))
    _check_status(r, 'claude')
    blocks = (r.json() or {}).get("content") or []
    text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
    tool_calls = [
        {"id": b.get("id", ""), "name": b.get("name", ""), "arguments": b.get("input") or {}}
        for b in blocks if b.get("type") == "tool_use"
    ]
    return {"content": text.strip(), "model": model,
            "via": "direct-claude", "tool_calls": tool_calls}


def _gemini(prompt: str, system: str | None,
            tools=None, image_b64: str | None = None) -> dict:
    key = resolve_key("gemini")
    if not key:
        raise ProviderError("auth", "no key filled for gemini (Keys Hub)")
    model = GEMINI_DEFAULT
    parts: list[dict] = [{"text": prompt}]
    if image_b64:
        parts.append({"inline_data": {"mime_type": "image/png", "data": image_b64}})
    payload: dict = {"contents": [{"parts": parts}]}
    if system:
        payload["systemInstruction"] = {"parts": [{"text": system}]}
    if tools:
        payload["tools"] = [{
            "functionDeclarations": [
                {
                    "name": t["name"],
                    "description": t.get("description", ""),
                    "parameters": t.get("parameters") or {"type": "object", "properties": {}},
                }
                for t in tools
            ]
        }]
    r = requests.post(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        params={"key": key}, json=payload, timeout=request_timeout(90, 15))
    _check_status(r, 'gemini')
    resp_parts = []
    try:
        resp_parts = r.json()["candidates"][0]["content"].get("parts") or []
    except Exception:
        resp_parts = []
    text = "".join(p.get("text", "") for p in resp_parts if isinstance(p, dict) and p.get("text"))
    tool_calls = []
    for p in resp_parts:
        fc = p.get("functionCall") if isinstance(p, dict) else None
        if isinstance(fc, dict) and fc.get("name"):
            tool_calls.append({"id": "", "name": fc["name"], "arguments": fc.get("args") or {}})
    if tool_calls:
        return {"content": text.strip(), "model": model, "via": "direct-gemini", "tool_calls": tool_calls}
    return finish(text, model, "direct-gemini")


def call_direct_video(prompt: str, video_b64: str, mime_type: str = "video/mp4",
                      system: str | None = None) -> dict:
    """Native video understanding via Gemini generateContent (inline video).

    Inline base64 keeps requests within roughly 18 MB total; callers trim
    clips before calling. Returns {content, model, via} via finish().
    """
    key = resolve_key("gemini")
    if not key:
        raise ProviderError("auth", "no key filled for gemini (Keys Hub)")
    if not video_b64:
        raise ProviderError("unavailable", "empty video payload")
    model = GEMINI_DEFAULT
    parts = [{"text": prompt},
             {"inline_data": {"mime_type": mime_type, "data": video_b64}}]
    payload: dict = {"contents": [{"parts": parts}]}
    if system:
        payload["systemInstruction"] = {"parts": [{"text": system}]}
    r = requests.post(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        params={"key": key}, json=payload, timeout=300)
    _check_status(r, 'gemini-video')
    try:
        text = r.json()["candidates"][0]["content"]["parts"][0]["text"]
    except Exception:
        text = ""
    if not text:
        raise ProviderError("unavailable", "gemini-video returned no text")
    return finish(text, model, "direct-gemini-video")


def call_direct(provider: str, prompt: str, system: str | None,
                tools=None, image_b64: str | None = None) -> dict:
    p = (provider or "").lower().strip()
    if p == "claude":
        return _claude(prompt, system, tools=tools, image_b64=image_b64)
    if p == "gemini":
        return _gemini(prompt, system, tools=tools, image_b64=image_b64)
    if p in OPENAI_COMPAT or p == "custom" or p in GPU_SLOTS:
        return _openai_compat(p, prompt, system, tools=tools, image_b64=image_b64)
    raise ProviderError("auth", f"unknown direct provider {provider!r}")
