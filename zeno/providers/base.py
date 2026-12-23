"""Shared provider plumbing."""
from __future__ import annotations

import time
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

_reply_deadline = ContextVar("reply_deadline", default=None)

_SESSION = None


def http_session():
    """One shared requests session: keeps TLS connections warm between
    replies instead of paying a handshake on every provider call."""
    global _SESSION
    if _SESSION is None:
        import requests
        from requests.adapters import HTTPAdapter

        _SESSION = requests.Session()
        _SESSION.mount("https://", HTTPAdapter(pool_connections=4, pool_maxsize=8))
        _SESSION.mount("http://", HTTPAdapter(pool_connections=4, pool_maxsize=8))
    return _SESSION


@contextmanager
def reply_budget(seconds):
    if seconds is None:
        yield
        return
    token = _reply_deadline.set(time.monotonic() + seconds)
    try:
        yield
    finally:
        _reply_deadline.reset(token)


def request_timeout(default: float, interactive: float | None = None) -> float:
    deadline = _reply_deadline.get()
    if deadline is None:
        return default
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise ProviderError("timeout", "Interactive reply timed out.")
    return min(default, interactive or default, remaining)


def cleanup_timeout(default: float) -> float:
    return min(default, 1) if _reply_deadline.get() is not None else default


def retry_after_seconds(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return float(value)
    except ValueError:
        try:
            return (parsedate_to_datetime(value) - datetime.now(timezone.utc)).total_seconds()
        except (TypeError, ValueError, OverflowError):
            return None


class ProviderError(RuntimeError):
    def __init__(self, kind: str, message: str, retry_after_s: float | None = None):
        super().__init__(message)
        self.kind = kind  # free_limit | unavailable | bad_reply | persona_leak | auth
        self.retry_after_s = retry_after_s


def is_free_limit_text(text: str) -> bool:
    t = (text or "").lower()
    return "free usage limit" in t or "free models work in opencode" in t or \
        "rate_limit" in t or "rate limit" in t


def finish(text: str, model: str, via: str) -> dict:
    return {"content": (text or "").strip(), "model": model, "via": via, "tool_calls": []}

# A transport can change model during fallback within one router attempt.
active_attempt = ContextVar("active_attempt", default=None)


def report_model(model):
    update = active_attempt.get()
    if update:
        update(model)


reply_text_sink = ContextVar("reply_text_sink", default=None)


def collect_reply(chunks, model: str, via: str) -> dict:
    """Retain a partial stream if it disconnects so another route cannot repeat it."""
    from ..turn_lifecycle import TurnCancelled

    fragments = []
    sink = reply_text_sink.get()
    interrupted = False
    try:
        for chunk in chunks:
            if not isinstance(chunk, str) or not chunk:
                continue
            fragments.append(chunk)
            if sink:
                sink(chunk)
    except TurnCancelled:
        raise
    except Exception:
        if not "".join(fragments).strip():
            raise
        interrupted = True
    text = "".join(fragments).strip()
    if not text:
        raise ProviderError("bad_reply", "This route returned no response.")
    result = finish(text, model, via)
    if interrupted:
        result["incomplete"] = True
    return result
