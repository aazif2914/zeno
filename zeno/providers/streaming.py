"""Provider event streams for ordinary text answers."""
from __future__ import annotations

import json
import requests

from ..config import custom_endpoint, resolve_key
from .base import ProviderError, collect_reply, http_session, request_timeout
from .direct import OPENAI_COMPAT, CLAUDE_DEFAULT, GEMINI_DEFAULT, _check_status


def call_streaming(provider: str, prompt: str, system: str) -> dict:
    key = resolve_key(provider)
    if not key:
        raise ProviderError("auth", "No saved API key.")
    messages = [{"role": "user", "content": prompt}]
    params = None
    if provider == "gemini":
        model = GEMINI_DEFAULT
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:streamGenerateContent"
        params = {"alt": "sse"}
        headers = {"x-goog-api-key": key}
        payload = {"systemInstruction": {"parts": [{"text": system}]},
                   "contents": [{"parts": [{"text": prompt}]}]}
    elif provider == "claude":
        model = CLAUDE_DEFAULT
        url = "https://api.anthropic.com/v1/messages"
        headers = {"x-api-key": key, "anthropic-version": "2023-06-01"}
        payload = {"system": system, "model": model, "max_tokens": 1024, "messages": messages, "stream": True}
    else:
        if provider in ("gpu_primary", "gpu_worker"):
            from .direct import live_gpu
            endpoint = live_gpu(provider)
            base, model, key = endpoint["base_url"], endpoint["model"], endpoint["api_key"]
        elif provider == "custom":
            endpoint = custom_endpoint()
            base, model = endpoint["base_url"], endpoint["model"]
            if not base or not model:
                raise ProviderError("auth", "Complete the custom endpoint settings.")
        else:
            base, model = OPENAI_COMPAT[provider]
        url = base.rstrip("/") + "/chat/completions"
        headers = {"Authorization": f"Bearer {key}"}
        payload = {"model": model, "messages": [{"role": "system", "content": system}] + messages,
                   "stream": True}

    reported_model = None
    def generate():
        nonlocal reported_model
        with http_session().post(url, headers=headers, params=params, json=payload, stream=True,
                           allow_redirects=False, timeout=(10, request_timeout(180)) if provider.startswith("gpu_") else request_timeout(90, 15)) as response:
            if provider.startswith("gpu_") and (response.status_code == 404 or response.status_code >= 500):
                from .direct import gpu_failure
                gpu_failure(provider)
            _check_status(response, provider)
            for event in response.iter_lines(chunk_size=96):
                request_timeout(90)
                if not event.startswith(b"data:"):
                    continue
                raw = event[5:].strip()
                if not raw or raw == b"[DONE]":
                    continue
                data = json.loads(raw)
                if provider.startswith("gpu_") and isinstance(data.get("model"), str) and data["model"].strip():
                    reported_model = data["model"].strip()
                if data.get("error"):
                    kind = (data.get("error") or {}).get("type", "")
                    raise ProviderError("rate_limit" if "rate_limit" in kind else "unavailable",
                                        "The streaming provider stopped.")
                if provider == "gemini":
                    for candidate in data.get("candidates") or []:
                        for part in candidate.get("content", {}).get("parts", []):
                            if not part.get("thought"):
                                yield part.get("text", "")
                        break
                elif provider == "claude":
                    delta = data.get("delta") or {}
                    if delta.get("type") == "text_delta":
                        yield delta.get("text", "")
                else:
                    choices = data.get("choices") or []
                    if choices:
                        yield (choices[0].get("delta") or {}).get("content") or ""

    def guarded():
        import requests
        try:
            yield from generate()
        except (requests.Timeout, requests.ConnectionError):
            if provider.startswith("gpu_"):
                from .direct import gpu_failure
                gpu_failure(provider)
            raise
    result = collect_reply(guarded(), model, f"direct-{provider}")
    if reported_model:
        result["model"] = reported_model
    return result
