"""Route chat to a keyed provider and coding work to OpenCode."""
from __future__ import annotations

import hashlib
import json
import math
import re
import time
import threading
from collections import deque
from contextvars import ContextVar
from time import monotonic as trace_clock

from ..config import interaction_settings, load_settings, resolve_key
from ..persona import SYSTEM_PROMPT, is_persona_leak
from ..private_text import mask_secrets
from ..turn_lifecycle import TurnCancelled, checkpoint
from .base import active_attempt, ProviderError, is_free_limit_text, reply_budget, reply_text_sink
from .direct import call_direct
from . import outcomes
from .ollama import call_ollama
from .streaming import call_streaming
from .opencode_local import call_local
from .opencode_service import call_service

DIRECT_ORDER = ("gemini", "groq", "opencode", "openrouter", "nvidia", "claude", "openai", "deepseek", "custom")
_CODING = re.compile(
    r"(?i)\b(?:debug|refactor|implement|compile|traceback|stack trace|pull request|"
    r"(?:build|create|make|design|develop|rebuild|redesign)\s+(?:me\s+)?(?:(?:a|an|my|our|the|this)\s+)?"
    r"(?:(?:new|simple|responsive|portfolio|e-?commerce|business|personal|small|static)\s+){0,3}"
    r"(?:web\s*site|site|landing page|web page)(?![\s-]+(?:map|visit|plan|inspection|survey|report)\b)|"
    r"code review|coding task|unit tests?|write (?:me )?(?:some )?(?:python|javascript|js|ts|html|css|sql|rust|go|java|c\+\+)?\s*code|"
    r"(?:write|build|create|fix|update|review|design|edit)\b.{0,40}\b"
    r"(?:python|javascript|typescript|code|function|module|tests?|repo(?:sitory)?|webapp|website|api endpoint|bug|database schema|architecture))\b"
)
_cooldown: dict[tuple[str, bytes], tuple[float, str] | float] = {}


def _cooldown_entry(ident) -> tuple[float, str]:
    raw = _cooldown.get(ident, 0.0)
    return raw if isinstance(raw, tuple) else (float(raw), "rate_limit")

_route_lock = threading.RLock()
_route_history = deque(maxlen=16)
_chat_samples = deque(maxlen=32)


def _record_chat(identity, elapsed, answered):
    with _route_lock:
        _chat_samples.append((trace_clock(), identity, elapsed, answered))


def _chat_order(order, identities):
    """Compare only recent ordinary chat attempts on the same saved keys."""
    from statistics import median
    now = trace_clock()
    with _route_lock:
        samples = tuple(_chat_samples)
    scores = {}
    for name in ("gemini","groq"):
        if name not in order or name not in identities:
            return order
        recent = [(seconds,ok) for at,key,seconds,ok in samples
                  if key == identities[name] and 0 <= now-at < 600][-6:]
        if len(recent) < 2:
            return order
        wins = [seconds for seconds,ok in recent if ok]
        scores[name] = (len(wins)/len(recent),median(wins) if wins else math.inf)
    first,second = sorted(scores,key=order.index)
    a,b = scores[first],scores[second]
    if b[0] > a[0] or (b[0] == a[0] and b[1] + .25 < .8*a[1]):
        return [second if item==first else first if item==second else item for item in order]
    return order
_active = {}
_revision = 0
route_observer = ContextVar("route_observer", default=None)


def route_revision():
    with _route_lock:
        return _revision


def _model_label(value):
    name = str(value or "")
    if mask_secrets(name) != name or not re.fullmatch(r"[\w./:+() -]{1,120}", name):
        return ""
    return name


def _direct_model(route):
    from .direct import CLAUDE_DEFAULT, GEMINI_DEFAULT, OPENAI_COMPAT, custom_endpoint
    if route in ("gpu_primary", "gpu_worker"):
        from .direct import probe_gpu_endpoint
        return probe_gpu_endpoint(route).get("model", "")
    if route == "custom":
        return custom_endpoint()["model"]
    return {"gemini": GEMINI_DEFAULT, "claude": CLAUDE_DEFAULT}.get(
        route, OPENAI_COMPAT.get(route, ("", ""))[1])

_service_cooldown: dict[str, float] = {}


def route_status() -> dict:
    from .ollama import selected_model
    cfg = load_settings()
    prefs = interaction_settings()
    configured = [name for name in DIRECT_ORDER if resolve_key(name)]
    models = {key: _model_label(_direct_model(key)) for key in configured}
    desktop = _model_label(cfg.get("default_model") or "muse-ember-1.1-free")
    models.update({"opencode-desktop": desktop, "ollama-local": selected_model(),
                   "opencode-local": ", ".join(_model_label(m) for m in (cfg.get("free_models") or [desktop]))})
    with _route_lock:
        now = time.monotonic()
        paused = {
            name: math.ceil(end - now)
            for (name, _), raw in _cooldown.items()
            for end, _kind in [_cooldown_entry((name, _)) if raw is not None else (0.0, "")]
            if end > now
        }
        paused.update({name: math.ceil(end - now) for name, end in _service_cooldown.items() if end > now})

        last = _route_history[0] if _route_history else None
        return {
            "active": [dict(item) for item in _active.values()],
            "models": models, "revision": _revision,
            "mode": "ollama" if prefs.get("local_only") else (cfg.get("mode") or "auto"),
            "prefer_ollama": bool(prefs.get("prefer_ollama")),
            "activity": list(_route_history),
            "outcomes": outcomes.recent(),
            "cooldowns": paused,
            "configured_keys": configured,
            "last_route": last,
        }


def _record(route, outcome, since, result=None):
    with _route_lock:
        _route_history.appendleft({"route": route, "outcome": outcome,
                                   "model": _model_label((result or {}).get("model")),
                                   "reason": (result or {}).get("reason", ""),
                                   "ms": round((trace_clock() - since) * 1000),
                                   "at": time.time()})


def _closed(route: str) -> bool:
    with _route_lock:
        deadline = _service_cooldown.get(route)
        return deadline is not None and deadline > time.monotonic()


def _pause_service(route: str, error) -> None:
    if (getattr(error, "kind", "") in ("rate_limit", "free_limit") or
            "HTTP 429" in str(error) or is_free_limit_text(str(error))):
        with _route_lock:
            _service_cooldown[route] = time.monotonic() + 60


def _try(route: str, call, model="", *, reason=""):
    global _revision
    request = outcomes.current.get()
    if request:
        request.reserve(route)
    started = trace_clock()
    first = None
    sink = reply_text_sink.get()

    def observe(chunk):
        nonlocal first
        if first is None and chunk.strip():
            first = round((trace_clock()-started)*1000)
        return sink(chunk)

    stream_token = reply_text_sink.set(observe) if sink else None
    key = object()
    item = {"route": route, "model": _model_label(model), "at": time.time(), "reason": reason}
    with _route_lock:
        _active[key] = item
        _revision += 1

    def update(candidate):
        global _revision
        with _route_lock:
            item["model"] = _model_label(candidate)
            _revision += 1

    token = active_attempt.set(update)
    result = None
    outcome = "unavailable"
    try:
        checkpoint()
        result = call()
        checkpoint()
        outcome = "partial" if result.get("incomplete") else "answered"
        return result
    except TurnCancelled:
        outcome = "cancelled"
        raise
    except Exception as error:
        if route.startswith("opencode-"):
            _pause_service(route, error)
        outcome = getattr(error, "kind", "unavailable")
        raise
    finally:
        if stream_token is not None:
            reply_text_sink.reset(stream_token)
        active_attempt.reset(token)
        if request:
            elapsed = round((trace_clock()-started)*1000)
            data = result if isinstance(result,dict) else {}
            actual = _model_label(data.get("model") or item["model"])
            identity = request.identities.get(route) if actual == model else None
            token_id = outcomes.record(request.task,route,actual,outcome,elapsed,
                first if first is not None else elapsed if result else None,
                identity=identity,cost=data.get("cost"),peak_bytes=data.get("peak_bytes"))
            outcomes.receipt.set(token_id)
        with _route_lock:
            _active.pop(key, None)
            _record(route, outcome, started, {**item, **(result or {}), "reason": reason})
            _revision += 1
        observer = route_observer.get()
        if observer:
            try:
                label = _model_label((result or {}).get("model") or item["model"])
                observer(route, outcome, round((trace_clock() - started) * 1000), label)
            except Exception:
                pass


def routing_purpose(text: str) -> str:
    """Classify the current request without an extra model call."""
    return "complex" if _CODING.search(text) else "chat"


def call_brain(prompt: str, system: str | None = None, tools=None,
               image_b64: str | None = None, model: str | None = None,
               provider: str | None = None, mode: str | None = None,
               purpose: str | None = None, *, text_only: bool = False,
               local_voice: tuple[str, str] | None = None,
               local_followup: tuple[str, str, list[dict[str, str]]] | None = None,
               brief_local_text: bool = False, policy: outcomes.Policy | None = None) -> dict:
    purpose = purpose or routing_purpose(prompt)
    task = "vision" if image_b64 else "tools" if tools else "code" if purpose in ("heavy","complex") else "chat"
    token = outcomes.current.set(outcomes.Request(task,policy or outcomes.Policy()))
    outcomes.receipt.set(None)
    try:
        return _route(prompt, system, tools, image_b64, model, provider, mode, purpose,
                      text_only, local_voice, local_followup, brief_local_text)
    finally:
        outcomes.current.reset(token)


def _validate_reply(result, tools):
    calls = result.get("tool_calls")
    if calls is not None and not isinstance(calls,list):
        raise ProviderError("bad_reply","Malformed tool request.")
    names = {tool["name"] for tool in tools or () if isinstance(tool,dict) and "name" in tool}
    for call in calls or ():
        fn = call.get("function",call) if isinstance(call,dict) else None
        if not isinstance(fn,dict) or fn.get("name") not in names:
            raise ProviderError("bad_reply","Unknown tool request.")
        args = fn.get("arguments",{})
        if isinstance(args,str):
            try:
                args = json.loads(args)
            except ValueError:
                args = None
        if not isinstance(args,dict):
            raise ProviderError("bad_reply","Malformed tool arguments.")
    return result


def _route(prompt, system, tools, image_b64, model, provider, mode, purpose,
           text_only, local_voice, local_followup, brief_local_text):
    evaluation = outcomes.current.get()
    prompt = mask_secrets(prompt)
    cfg = load_settings()
    mode = (mode or cfg.get("mode") or "auto").lower()
    system = mask_secrets(system) if system is not None else SYSTEM_PROMPT
    model_id = model or cfg.get("default_model") or "muse-ember-1.1-free"
    errors: list[str] = []
    rate_limited = False

    if text_only and (tools or image_b64):
        raise ProviderError("unavailable", "This surface supports text generation only.")

    adaptive_first = ""

    def ask_direct(name: str) -> dict:
        def request():
            req_prompt = prompt
            if (name in ("custom","gpu_primary","gpu_worker") and not tools and not image_b64
                    and evaluation.policy == outcomes.Policy() and interaction_settings().get("local_web_search", True)
                    and not interaction_settings().get("local_only", False)):
                from .local_web import enrich_prompt_with_web
                req_prompt = enrich_prompt_with_web(prompt)
            result = (call_streaming(name, req_prompt, system)
                      if reply_text_sink.get() is not None and not tools and not image_b64
                      else call_direct(name, req_prompt, system, tools=tools, image_b64=image_b64))
            if not result.get("content") and not result.get("tool_calls"):
                raise ProviderError("bad_reply", f"{name}: empty reply")
            if not tools and is_persona_leak(result.get("content", "")) and reply_text_sink.get() is None:
                raise ProviderError("persona_leak", f"{name}: assistant identity mismatch")
            return _validate_reply(result, tools)
        reason = "Cloud GPU endpoint" if name in ("custom","gpu_primary","gpu_worker") else ("Saved API key for chat" if purpose not in ("complex", "heavy") else "OpenCode unavailable")
        if name == adaptive_first:
            reason = "Recent chat reliability and response time"
        if provider:
            reason = "Selected explicitly"
        if name in evaluation.identities and evaluation.explanation:
            reason = evaluation.explanation
        return _try(name, request, _direct_model(name), reason=reason)

    if interaction_settings().get("local_only") or cfg.get("zeno_mode")=="local":
        mode = "ollama"
    if mode != "ollama" and cfg.get("zeno_mode") == "instant" and provider in ("gpu_primary", "gpu_worker"):
        raise ProviderError("unavailable", "Choose Power to use a GPU.")
    if provider and mode != "ollama":
        if not evaluation.eligible(provider):
            raise ProviderError("unavailable","Selected provider exceeds permissions or budget.")
        if provider in ("gpu_primary","gpu_worker"):
            from .direct import probe_gpu_endpoint
            health = probe_gpu_endpoint(provider)
            if (not health.get("ok") or health.get("mode") != "llm"
                    or (image_b64 and not health.get("vision"))
                    or (tools and not health.get("tools",True))):
                raise ProviderError("unavailable","Selected GPU cannot handle this request.")
        return ask_direct(provider)
    purpose = purpose or routing_purpose(prompt)
    if mode == "ollama" and (tools or image_b64):
        from .ollama import call_ollama_vision, call_ollama_tools
        if tools:
            return _try("ollama-local", lambda: call_ollama_tools(prompt, system, tools, image_b64),
                        reason="Local tools")
        return _try("ollama-local", lambda: call_ollama_vision(prompt, image_b64), reason="Local vision")
    offline_eligible = not tools and not image_b64 and (purpose not in ("complex", "heavy") or cfg.get("zeno_mode")=="local")
    offline_attempted = False

    def offline():
        nonlocal offline_attempted
        offline_attempted = True
        reason = "Local-only setting" if mode == "ollama" else "Other routes unavailable" if errors else "Prefer Ollama"
        # An exhausted remote deadline must leave the offline fallback a chance to start.
        with reply_budget(32):
            from .ollama import selected_model
            if local_voice is not None:
                local_prompt, local_system = map(mask_secrets, local_voice)
                return _try("ollama-local", lambda: call_ollama(local_prompt, local_system, brief_voice=True),
                            selected_model(), reason=reason)
            if local_followup is not None:
                current, instructions, recent = local_followup
                history = [{"role": message["role"], "content": mask_secrets(message["content"])}
                           for message in recent]
                cur_prompt = mask_secrets(current)
                if (mode != "ollama" and evaluation.policy == outcomes.Policy() and interaction_settings().get("local_web_search", True)
                        and not interaction_settings().get("local_only", False)):
                    from .local_web import enrich_prompt_with_web
                    cur_prompt = enrich_prompt_with_web(cur_prompt)
                return _try("ollama-local", lambda: call_ollama(cur_prompt, mask_secrets(instructions),
                                                               brief_text=brief_local_text, history=history),
                            selected_model(), reason=reason)
            loc_prompt = prompt
            if (mode != "ollama" and evaluation.policy == outcomes.Policy() and interaction_settings().get("local_web_search", True)
                    and not interaction_settings().get("local_only", False)):
                from .local_web import enrich_prompt_with_web
                loc_prompt = enrich_prompt_with_web(prompt)
            return _try("ollama-local", lambda: call_ollama(loc_prompt, system), selected_model(), reason=reason)

    prefs = interaction_settings()
    gpu_chat = cfg.get("zeno_mode") == "power" and prefs.get("gpu_for_chat")
    if mode == "ollama" or (mode == "auto" and offline_eligible and prefs["prefer_ollama"] and not gpu_chat):
        if not offline_eligible:
            raise ProviderError("unavailable", "Ollama is reserved for ordinary text requests.")
        try:
            return offline()
        except TurnCancelled:
            raise
        except Exception as error:
            errors.append("Ollama: offline model unavailable")
            if mode == "ollama":
                raise ProviderError(
                    getattr(error, "kind", "unavailable"),
                    "Ollama isn't running locally. Turn off Local-only in Settings or add an API key in Connections.",
                ) from error
    heavy = purpose in ("complex", "heavy")
    attempted_gpu = False

    def try_gpu():
        nonlocal attempted_gpu
        from .direct import probe_gpu_endpoint
        if attempted_gpu or cfg.get("zeno_mode") in ("instant","local"):
            return None
        attempted_gpu = True
        for slot in ("gpu_primary", "gpu_worker"):
            if not evaluation.eligible(slot):
                continue
            if not resolve_key("custom" if slot == "gpu_primary" else slot):
                continue
            try:
                health = probe_gpu_endpoint(slot)
                if (health.get("ok") and health.get("mode") == "llm"
                        and (not tools or health.get("tools",True))
                        and (not image_b64 or health.get("vision"))):
                    return ask_direct(slot)
            except TurnCancelled:
                raise
            except Exception:
                errors.append(f"{slot}: unavailable")
        return None

    force_chat = not heavy and gpu_chat
    if mode in ("auto", "direct") and (force_chat or (heavy and prefs.get("gpu_for_heavy", True))):
        hit = try_gpu()
        if hit:
            return hit

    tried_keys = set()

    def try_direct_keys(*, remaining=False) -> dict | None:
        nonlocal rate_limited, adaptive_first
        from ..config import custom_endpoint as _ce, primary_gpu_configured
        order = [x for x in DIRECT_ORDER if x != "custom"]
        if cfg.get("zeno_mode") in ("instant","power") and not primary_gpu_configured() and not prefs.get("prefer_colab"):
            ep = _ce()
            if ep.get("base_url") and ".trycloudflare.com" not in ep["base_url"]:
                order.append("custom")
        if not heavy and prefs.get("prefer_colab") and not primary_gpu_configured() and resolve_key("custom"):
            ep = _ce()
            if ep.get("base_url") and ep.get("model"):
                order = ["custom"] + [x for x in order if x != "custom"]
        elif mode == "direct" and not heavy and not primary_gpu_configured() and "custom" not in order:
            order.append("custom")
        order = [name for name in order if name not in tried_keys and evaluation.eligible(name)
                 and (not image_b64 or name in ("gemini","openai","claude"))
                 and resolve_key(name)]
        peers = {}
        if mode == "auto" and purpose == "chat" and not (tools or image_b64 or model):
            for name in ("gemini","groq"):
                saved = resolve_key(name)
                if saved:
                    peers[name] = (name,hashlib.sha256(saved.encode()).digest(),_direct_model(name))
            preferred = _chat_order(order,peers)
            if preferred != order:
                adaptive_first = next(n for n in preferred if n in peers)
                order = preferred
        eligibility_time = time.monotonic() if order else 0
        if mode == "auto" and not model:
            for name in order:
                key = resolve_key(name)
                identity = (name, hashlib.sha256(key.encode()).digest())
                if _cooldown_entry(identity)[0] <= eligibility_time:
                    evaluation.identities[name] = outcomes.signature(name, key, _direct_model(name))
            available = [name for name in order if name in evaluation.identities]
            order = outcomes.rank(available, evaluation) + [name for name in order if name not in available]
        for name in order:
            if not evaluation.eligible(name):
                continue
            tried_keys.add(name)
            key = resolve_key(name)
            if not key:
                continue
            identity = (name, hashlib.sha256(key.encode()).digest())
            cd_until, cd_kind = _cooldown_entry(identity)
            if cd_until > eligibility_time:
                if cd_kind == "rate_limit":
                    rate_limited = True
                    errors.append(f"{name}: rate limit cooldown")
                else:
                    errors.append(f"{name}: {cd_kind} cooldown")
                continue
            started = trace_clock()
            try:
                answer = ask_direct(name)
                if name in peers:
                    _record_chat(peers[name], trace_clock() - started, not answer.get("incomplete"))
                return answer
            except TurnCancelled:
                raise
            except Exception as error:
                if name in peers:
                    _record_chat(peers[name], trace_clock() - started, False)
                if isinstance(error, ProviderError) and error.kind == "rate_limit":
                    delay = error.retry_after_s
                    if delay is None or not math.isfinite(delay):
                        delay = 60
                    with _route_lock:
                        _cooldown[identity] = (time.monotonic() + max(1, delay), "rate_limit")
                    errors.append(f"{name}: rate limited")
                    rate_limited = True
                    if not remaining and mode == "auto" and purpose not in ("complex", "heavy"):
                        return None
                    continue
                if isinstance(error, ProviderError) and error.kind in ("auth", "gone"):
                    if len(key) >= 8:
                        with _route_lock:
                            _cooldown[identity] = (time.monotonic() + 600, error.kind)
                    errors.append(mask_secrets(str(error))[:80])
                    continue
                errors.append(mask_secrets(str(error))[:80] if isinstance(error, ProviderError) else f"{name}: API request failed")
        return None

    direct_attempted = False
    if mode == "direct" or (mode == "auto" and purpose not in ("complex", "heavy")):
        direct_attempted = True
        hit = try_direct_keys()
        if hit is not None:
            return hit
        if not heavy and (prefs.get("gpu_for_chat") or rate_limited):
            hit = try_gpu()
            if hit:
                return hit
        if mode == "direct":
            raise ProviderError("unavailable", "Direct mode: no configured key worked. " + "; ".join(errors))

    service_reason = ("API rate limited" if rate_limited else "Coding request" if purpose in ("complex", "heavy")
                      else "Earlier routes unavailable" if errors else "Selected OpenCode" if mode != "auto"
                      else "No API key available")
    if mode in ("auto", "service"):
        try:
            if _closed("opencode-desktop"):
                raise ProviderError("cooldown", "OpenCode Desktop cooling down.")
            if text_only:
                return _try("opencode-desktop", lambda: call_service(prompt, system, model_id, text_only=True),
                            model_id, reason=service_reason)
            return _try("opencode-desktop", lambda: call_service(prompt, system, model_id, image_b64=image_b64, tools=tools),
                        model_id, reason=service_reason)
        except TurnCancelled:
            raise
        except Exception as error:
            errors.append(f"OpenCode desktop: {error}")
            if mode == "service":
                raise ProviderError("unavailable", errors[-1]) from error
    if mode in ("auto", "local") and not image_b64 and not text_only:
        try:
            if _closed("opencode-local"):
                raise ProviderError("cooldown", "OpenCode local service cooling down.")
            return _try("opencode-local", lambda: call_local(prompt, system, cfg.get("free_models") or [model_id],
                        cfg.get("local_url") or "", tools=tools), reason=service_reason)
        except TurnCancelled:
            raise
        except Exception as error:
            errors.append(f"OpenCode local: {error}")
    elif mode == "local":
        errors.append("Local OpenCode does not support images")
    if mode == "auto" and (not direct_attempted or rate_limited):
        hit = try_direct_keys(remaining=direct_attempted)
        if hit is not None:
            return hit
    if mode == "auto" and offline_eligible and not offline_attempted:
        try:
            return offline()
        except TurnCancelled:
            raise
        except Exception:
            errors.append("Ollama: offline model unavailable")
    raise ProviderError("unavailable", "No route answered. " + " | ".join(errors))


_MULTI_STEP_RE = re.compile(
    r"\b(?:first|second|then|finally|after that|step[- ]?by[- ]?step|workflow|compare|reconcile|automate|draft)\b",
    re.I,
)
_REASON_RE = re.compile(
    r"\b(?:analy[sz]e|explain why|prove|trade[- ]?off|optimi[sz]\w*|strategy|architect\w*|multi[- ]?agent|budget|forecast|tax|margin|discount)\b",
    re.I,
)


def classify_complexity(prompt: str, *, has_image: bool = False) -> dict:
    """Pure deterministic prompt complexity classifier (zero LLM calls, never echoes prompt text)."""
    text = str(prompt or "")
    words = len(text.split())
    signals: list[str] = []
    score = min(35, words // 3)
    if has_image:
        signals.append("image")
        score = max(score, 65)
    if _CODING.search(text):
        signals.append("coding")
        score = max(score, 75)
    steps_hits = len(_MULTI_STEP_RE.findall(text))
    if steps_hits >= 2:
        signals.append("multi_step")
        score = max(score, 70)
    elif steps_hits == 1:
        signals.append("structured")
        score += 15
    if _REASON_RE.search(text):
        signals.append("reasoning")
        score = max(score, 55)
    score = min(100, max(0, score))
    if "coding" in signals:
        tier, rec = "coding", "opencode"
    elif "image" in signals:
        tier, rec = "vision", "gpu_flagship"
    elif "multi_step" in signals:
        tier, rec = "workflow", "gpu_flagship"
    elif score >= 55:
        tier, rec = "complex", "gpu_flagship"
    elif score >= 25:
        tier, rec = "standard", "fast_cloud"
    else:
        tier, rec = "trivial", "fast_cloud"
    return {"tier": tier, "score": score, "signals": signals, "recommended_tier": rec}


def explain_route(
    task: str,
    prompt: str,
    *,
    candidates=None,
    policy=None,
    local_only: bool = False,
    has_image: bool = False,
) -> dict:
    """Select and explain the eligible route under privacy, cooldown, budget, and live RAM guards."""
    comp = classify_complexity(prompt, has_image=has_image)
    mem = outcomes.system_memory()
    avail_mb = (mem["available_bytes"] // (1024 * 1024)) if isinstance(mem, dict) else None
    rejected: list[dict] = []
    chosen = None
    for cand in (candidates or ()):
        if not isinstance(cand, dict) or not isinstance(cand.get("route"), str) or not cand["route"].strip():
            continue
        name = cand["route"].strip()
        safe_name = mask_secrets(name)
        if policy is not None and not policy.permits(name, policy.budget):
            reason = "not_allowed" if (policy.allowed is not None and name not in policy.allowed) else "budget"
            rejected.append({"route": safe_name, "reason": reason})
            continue
        if local_only and cand.get("local") is not True:
            rejected.append({"route": safe_name, "reason": "local_only"})
            continue
        if cand.get("cooldown") is True:
            rejected.append({"route": safe_name, "reason": "cooldown"})
            continue
        if "min_ram_mb" in cand and cand.get("min_ram_mb") is not None:
            min_ram = cand["min_ram_mb"]
            try:
                ram_ok = type(min_ram) in (int, float) and math.isfinite(min_ram) and min_ram >= 0
            except OverflowError:
                ram_ok = False
            if not ram_ok:
                rejected.append({"route": safe_name, "reason": "invalid_ram"})
                continue
            if avail_mb is not None and min_ram > avail_mb:
                rejected.append({"route": safe_name, "reason": "low_ram"})
                continue
        if chosen is None:
            chosen = safe_name
    return {
        "task": mask_secrets(str(task or "")),
        "chosen": chosen,
        "complexity": comp,
        "available_ram_mb": avail_mb,
        "rejected": rejected,
    }
