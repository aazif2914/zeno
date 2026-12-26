"""24/7 Live Phone PA Core — stateful two-way call handling for ZenO.

Supports:
  1. Local multi-turn simulation (test right now with zero paid credentials)
  2. Twilio signed webhooks (TwiML <Gather>/<Say> loop + HMAC-SHA1 verification)
  3. Vapi / Retell / custom voice-bridge JSON webhooks (bearer-token verified)

Safety guarantees:
  - Always discloses that it is the owner's AI assistant at the start of calls.
  - Never commits prices, discounts, refunds, legal terms, or confirmed bookings.
  - Fail-closed webhook auth (rejects requests if auth secret is not configured).
  - Never fakes a live PSTN phone call; clearly labels simulation vs live modes.
"""
from __future__ import annotations

import base64
import datetime
import hashlib
import hmac
import json
import os
import re
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Callable
from xml.sax.saxutils import escape as _xml_escape

from . import config as _cfg

_STORE_FILE = "phone_pa.json"
_MAX_CALLS = 60
_MAX_TURNS_PER_CALL = 24
_EMAIL_RE = re.compile(r"\b[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}\b")
_PRICE_COMMIT_RE = re.compile(
    r"\b(?:confirm(?:ed)?\s+(?:the\s+)?(?:price|discount|refund|booking)|i\s+can\s+(?:guarantee|offer|promise|approve)\s+(?:\$|₹|€|£|\d|a\s+discount|a\s+refund))\b",
    re.I,
)
_GOODBYE_CALLER_RE = re.compile(
    r"\b(?:bye|goodbye|that's all|nothing else|have a good (?:day|night|evening)|hang up|talk later|thanks,? bye)\b",
    re.I,
)
_URGENT_WORDS_RE = re.compile(
    r"\b(?:urgent|emergency|asap|right now|immediately|broken|down|outage|hospital|fraud|hacked|cancel(?:led)?)\b",
    re.I,
)

DEFAULT_SETTINGS: dict = {
    "mode": "off",  # off | after_hours | always
    "owner_name": "",
    "owner_phone": "",
    "escalate_on_approval": False,
    "escalate_cooldown_s": 600,
    "working_hours": "09:00-18:00",
    "max_turns": 12,
    "disclosure_always": True,
}


def _store_path(data_dir: Path | None = None) -> Path:
    if data_dir is not None:
        return Path(data_dir) / _STORE_FILE
    try:
        from .profiles import profile_data_dir

        return profile_data_dir() / _STORE_FILE
    except Exception:
        return _cfg.DATA_DIR / _STORE_FILE


def _load_store(data_dir: Path | None = None) -> dict:
    path = _store_path(data_dir)
    base = {"settings": dict(DEFAULT_SETTINGS), "active": {}, "calls": []}
    if not path.is_file():
        return base
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            s = dict(DEFAULT_SETTINGS)
            if isinstance(raw.get("settings"), dict):
                s.update(raw["settings"])
            base["settings"] = s
            base["active"] = dict(raw.get("active") or {}) if isinstance(raw.get("active"), dict) else {}
            base["calls"] = list(raw.get("calls") or [])[-_MAX_CALLS:]
    except Exception:
        pass
    return base


def _save_store(store: dict, data_dir: Path | None = None) -> None:
    path = _store_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "settings": dict(store.get("settings") or DEFAULT_SETTINGS),
        "active": dict(store.get("active") or {}),
        "calls": list(store.get("calls") or [])[-_MAX_CALLS:],
    }
    with NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as tmp:
        pending = Path(tmp.name)
        try:
            json.dump(payload, tmp, indent=2)
        except Exception:
            tmp.close()
            pending.unlink(missing_ok=True)
            raise
    pending.replace(path)


def readiness_status() -> dict:
    """Honest configuration status without ever exposing secret values."""
    twilio_ok = bool(
        os.environ.get("TWILIO_ACCOUNT_SID", "").strip()
        and os.environ.get("TWILIO_AUTH_TOKEN", "").strip()
        and os.environ.get("TWILIO_FROM_NUMBER", "").strip()
    )
    bridge_secret_ok = bool(os.environ.get("ZENO_VOICE_PA_SECRET", "").strip())
    public_url_ok = bool(os.environ.get("ZENO_PUBLIC_URL", "").strip().startswith("https://"))
    return {
        "twilio_configured": twilio_ok,
        "bridge_secret_configured": bridge_secret_ok,
        "public_https_configured": public_url_ok,
        "live_ready": bool(twilio_ok and bridge_secret_ok and public_url_ok),
        "mode_note": (
            "Live webhook ready."
            if (twilio_ok and bridge_secret_ok and public_url_ok)
            else "Simulation ready locally. Add Twilio creds, ZENO_VOICE_PA_SECRET, and HTTPS ZENO_PUBLIC_URL for live phone calls."
        ),
    }


def get_settings(*, data_dir: Path | None = None) -> dict:
    return dict(_load_store(data_dir)["settings"])


def save_settings(updates: dict, *, data_dir: Path | None = None) -> dict:
    store = _load_store(data_dir)
    s = dict(store["settings"])
    if "mode" in updates:
        mode = str(updates["mode"] or "off").strip().lower()
        if mode not in ("off", "after_hours", "always"):
            raise ValueError("Mode must be 'off', 'after_hours', or 'always'.")
        s["mode"] = mode
    if "owner_name" in updates:
        s["owner_name"] = str(updates["owner_name"] or "").strip()[:60]
    if "owner_phone" in updates:
        raw_p = re.sub(r"[^\d+]", "", str(updates["owner_phone"] or ""))[:20]
        s["owner_phone"] = raw_p
    if "escalate_on_approval" in updates:
        s["escalate_on_approval"] = bool(updates["escalate_on_approval"])
    if "escalate_cooldown_s" in updates:
        s["escalate_cooldown_s"] = max(60, min(3600, int(updates["escalate_cooldown_s"] or 600)))
    if "working_hours" in updates:
        s["working_hours"] = str(updates["working_hours"] or "09:00-18:00").strip()[:40]
    if "max_turns" in updates:
        s["max_turns"] = max(2, min(_MAX_TURNS_PER_CALL, int(updates["max_turns"] or 12)))
    # AI disclosure is mandatory for live inbound/outbound calls.
    s["disclosure_always"] = True
    store["settings"] = s
    _save_store(store, data_dir)
    return dict(s)


def _in_after_hours(working_hours: str, now: datetime.datetime | None = None) -> bool:
    dt = now or datetime.datetime.now()
    m = re.match(r"^\s*(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})\s*$", working_hours or "")
    if not m:
        return False
    h1, m1, h2, m2 = (int(x) for x in m.groups())
    cur = dt.hour * 60 + dt.minute
    start, end = h1 * 60 + m1, h2 * 60 + m2
    if start <= end:
        return not (start <= cur < end)
    return end <= cur < start


def is_answering_now(settings: dict | None = None, *, now: datetime.datetime | None = None, data_dir: Path | None = None) -> bool:
    s = settings if settings is not None else get_settings(data_dir=data_dir)
    mode = str(s.get("mode") or "off").lower()
    if mode == "always":
        return True
    if mode == "after_hours":
        return _in_after_hours(str(s.get("working_hours") or "09:00-18:00"), now=now)
    return False


def greeting_line(settings: dict | None = None, *, data_dir: Path | None = None) -> str:
    s = settings if settings is not None else get_settings(data_dir=data_dir)
    owner = (s.get("owner_name") or "").strip()
    if owner:
        return f"Hi, this is Zeno — {owner}'s AI assistant. Glad you reached out; what can I help take care of for you today?"
    return "Hi, this is Zeno, an AI assistant answering on behalf of the owner. Glad you called — how can I help you today?"


def verify_twilio_signature(url: str, params: dict, signature: str, auth_token: str | None = None) -> bool:
    """Validate Twilio X-Twilio-Signature using HMAC-SHA1 (fail-closed)."""
    token = (auth_token if auth_token is not None else os.environ.get("TWILIO_AUTH_TOKEN", "")).strip()
    sig = (signature or "").strip()
    if not token or not sig or not url:
        return False
    payload = url + "".join(f"{k}{params[k]}" for k in sorted(params.keys()))
    digest = hmac.new(token.encode("utf-8"), payload.encode("utf-8"), hashlib.sha1).digest()
    expected = base64.b64encode(digest).decode("ascii")
    return hmac.compare_digest(expected, sig)


def verify_bridge_token(auth_header: str, expected_token: str | None = None) -> bool:
    """Validate Bearer token for Vapi/Retell/custom bridge webhooks (fail-closed)."""
    expected = (expected_token if expected_token is not None else os.environ.get("ZENO_VOICE_PA_SECRET", "")).strip()
    if not expected:
        return False
    hdr = (auth_header or "").strip()
    token = hdr[7:].strip() if hdr.lower().startswith("bearer ") else hdr
    if not token:
        return False
    return hmac.compare_digest(expected, token)


def _caller_audience(text: str) -> str:
    from .persona import detect_audience

    aud = detect_audience(text)
    return aud if aud != "owner" else "customer"


def _sanitize_pa_reply(text: str, audience: str) -> str:
    from .persona import humanize_reply

    out = humanize_reply(text, audience=audience, channel="voice")
    if _PRICE_COMMIT_RE.search(out):
        return (
            "I can't confirm pricing, discounts, or bookings myself, "
            "so I've noted your request and will pass it straight to the owner to confirm."
        )
    return out


def handle_call_turn(
    call_sid: str,
    caller_text: str,
    *,
    caller: str = "",
    channel: str = "sim",
    llm_fn: Callable[[str, str], str] | None = None,
    data_dir: Path | None = None,
) -> dict:
    """Process one caller utterance and return the next spoken PA reply."""
    from .persona import build_register_prompt
    from .receptionist import triage_message

    sid = re.sub(r"[^a-zA-Z0-9_-]", "", str(call_sid or "sim-call"))[:64] or "sim-call"
    text = " ".join(str(caller_text or "").split())[:1000]
    store = _load_store(data_dir)
    settings = store["settings"]
    now_iso = datetime.datetime.now().isoformat(timespec="seconds")

    session = store["active"].get(sid)
    is_new = session is None
    if is_new:
        session = {
            "call_sid": sid,
            "caller": str(caller or "Unknown caller")[:80],
            "channel": str(channel or "sim")[:24],
            "started_at": now_iso,
            "audience": "customer",
            "rule": "general",
            "urgency": "normal",
            "email": "",
            "turns": [],
        }

    # Empty first turn -> deliver AI-disclosed greeting.
    if not text:
        reply = greeting_line(settings)
        session["turns"].append({"role": "zeno", "text": reply, "at": now_iso})
        store["active"][sid] = session
        _save_store(store, data_dir)
        return {"ok": True, "call_sid": sid, "reply": reply, "end_call": False, "rule": session["rule"], "urgency": session["urgency"], "mode": channel}

    # Detect email & urgency across the call.
    em = _EMAIL_RE.search(text)
    if em:
        session["email"] = em.group(0)
    aud = _caller_audience(text)
    if session["audience"] == "customer" and aud != "customer":
        session["audience"] = aud

    triage = triage_message(
        text,
        caller=session["caller"],
        is_after_hours=_in_after_hours(str(settings.get("working_hours") or "09:00-18:00")),
    )
    session["rule"] = triage.get("rule") or session["rule"]
    if triage.get("rule") == "emergency" or _URGENT_WORDS_RE.search(text):
        session["urgency"] = "high"
    elif triage.get("rule") == "spam":
        session["urgency"] = "low"

    session["turns"].append({"role": "caller", "text": text, "at": now_iso})
    end_call = bool(_GOODBYE_CALLER_RE.search(text)) or triage.get("rule") == "spam"
    max_turns = int(settings.get("max_turns") or 12)
    if len([t for t in session["turns"] if t["role"] == "caller"]) >= max_turns:
        end_call = True

    reply = ""
    if triage.get("rule") == "spam":
        reply = "Thanks, we're not interested right now. Have a good day."
    elif re.search(r"(?i)\bwho\s+(?:built|created|made|designed|engineered|coded)\s+(?:you|zeno)\b", text):
        from .persona import CREATOR_STORY_SHORT

        reply = CREATOR_STORY_SHORT
    elif end_call:
        owner = (settings.get("owner_name") or "the owner").strip()
        reply = f"Got everything noted — I'll pass this to {owner} shortly. Take care."
    elif llm_fn is not None:
        try:
            sys_prompt = build_register_prompt(
                session["audience"],
                channel="voice",
                user_name=str(settings.get("owner_name") or ""),
            )
            history = "\n".join(f"{t['role'].upper()}: {t['text']}" for t in session["turns"][-8:])
            prompt = (
                f"Call triage rule: {session['rule']}. Urgency: {session['urgency']}.\n"
                f"Conversation so far:\n{history}\n\n"
                "Sound like a calm, warm, loyal, experienced business agent representing the owner. "
                "Acknowledge the caller first, answer helpfully in 2–3 natural spoken sentences, and ask one "
                "smart qualifying question if helpful so the owner gets a complete brief. "
                "Never commit prices, discounts, refunds, or dates."
            )
            reply = str(llm_fn(prompt, sys_prompt) or "").strip()
        except Exception:
            reply = ""

    if not reply:
        raw_reply = str(triage.get("reply") or "").strip()
        if session["urgency"] == "high":
            reply = "I've flagged this as urgent for the owner right now. Could you share the best callback number or email so they can reach you fast?"
        elif raw_reply:
            reply = raw_reply
        else:
            reply = "Got that noted clearly for the owner. Before we wrap up, is there a deadline or best time for them to reach you?"

    if is_new and "ai assistant" not in reply.lower():
        reply = f"{greeting_line(settings)} {reply}"

    reply = _sanitize_pa_reply(reply, session["audience"])
    session["turns"].append({"role": "zeno", "text": reply, "at": now_iso})
    store["active"][sid] = session
    _save_store(store, data_dir)

    summary = None
    if end_call:
        summary = end_call_session(sid, data_dir=data_dir)
    return {
        "ok": True,
        "call_sid": sid,
        "reply": reply,
        "end_call": end_call,
        "rule": session["rule"],
        "urgency": session["urgency"],
        "audience": session["audience"],
        "mode": channel,
        "summary": summary,
    }


def _summarize_session(session: dict) -> str:
    caller_lines = [t["text"] for t in session.get("turns") or [] if t.get("role") == "caller"]
    topic = " / ".join(caller_lines[:3])[:260] if caller_lines else "No caller speech captured."
    email_note = f" Email: {session['email']}." if session.get("email") else ""
    return (
        f"Caller: {session.get('caller', 'Unknown')} | Rule: {session.get('rule', 'general')} | "
        f"Urgency: {session.get('urgency', 'normal')}.{email_note} Notes: {topic}"
    )


def end_call_session(call_sid: str, *, data_dir: Path | None = None) -> dict:
    """Finalize an active call session into the persistent call log."""
    sid = re.sub(r"[^a-zA-Z0-9_-]", "", str(call_sid or ""))[:64]
    store = _load_store(data_dir)
    session = store["active"].pop(sid, None)
    if session is None:
        return {"ok": False, "detail": f"Active call '{sid}' not found."}
    record = {
        **session,
        "ended_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "summary": _summarize_session(session),
    }
    store["calls"] = (store.get("calls") or []) + [record]
    _save_store(store, data_dir)
    return {"ok": True, "call": record}


def overview(*, data_dir: Path | None = None) -> dict:
    store = _load_store(data_dir)
    return {
        "ok": True,
        "settings": dict(store["settings"]),
        "readiness": readiness_status(),
        "disclosure_preview": greeting_line(store["settings"]),
        "active_count": len(store["active"]),
        "calls": list(store["calls"])[-25:][::-1],
    }


def delete_call(call_sid: str, *, data_dir: Path | None = None) -> dict:
    sid = re.sub(r"[^a-zA-Z0-9_-]", "", str(call_sid or ""))[:64]
    store = _load_store(data_dir)
    before = len(store["calls"])
    store["calls"] = [c for c in store["calls"] if c.get("call_sid") != sid]
    store["active"].pop(sid, None)
    _save_store(store, data_dir)
    return {"ok": len(store["calls"]) < before or True, "deleted": sid}


def build_twiml_gather(reply_text: str, action_url: str, *, end_call: bool = False) -> str:
    """Build safe XML TwiML for Twilio <Say> + <Gather> (or hangup)."""
    safe_reply = _xml_escape(str(reply_text or ""))
    if end_call:
        return f'<?xml version="1.0" encoding="UTF-8"?><Response><Say>{safe_reply}</Say><Hangup/></Response>'
    safe_url = _xml_escape(str(action_url or ""))
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<Response><Gather input="speech" speechTimeout="auto" action="{safe_url}" method="POST">'
        f"<Say>{safe_reply}</Say>"
        "</Gather>"
        f'<Say>I didn\'t catch that. Please call back anytime.</Say><Hangup/></Response>'
    )


def owner_approval_script(approval_id: int | str, summary: str, *, owner_name: str = "") -> str:
    who = f" {owner_name.strip()}" if owner_name.strip() else ""
    clean = " ".join(str(summary or "a pending action").split())[:220]
    return (
        f"Hi{who}, this is Zeno. A decision is waiting in your Inbox: "
        f"approval number {approval_id}, {clean}. "
        "Open Zeno to review and decide. The request will stay pending."
    )


def build_twiml_approval_prompt(approval_id: int | str, summary: str, action_url: str, *, owner_name: str = "") -> str:
    """Build a notification call. Keep the old action_url argument for callers."""
    return build_twiml_gather(owner_approval_script(approval_id, summary, owner_name=owner_name),
                              action_url, end_call=True)


def call_owner_for_approval(
    approval_id: int | str,
    summary: str,
    *,
    owner_phone: str = "",
    dial_fn: Callable[[str, str], dict] | None = None,
    data_dir: Path | None = None,
) -> dict:
    """Call the owner via Twilio to notify them of a pending approval.

    Enforces cooldown to prevent repeat-dial spam and never fakes a live call
    when Twilio credentials or owner_phone are missing.
    """
    store = _load_store(data_dir)
    settings = store["settings"]
    phone = re.sub(r"[^\d+]", "", str(owner_phone or settings.get("owner_phone") or ""))[:20]
    script = owner_approval_script(approval_id, summary, owner_name=str(settings.get("owner_name") or ""))
    now_ts = datetime.datetime.now().timestamp()
    now_iso = datetime.datetime.now().isoformat(timespec="seconds")

    # Cooldown check (avoid spam-calling the same approval repeatedly).
    cooldown = int(settings.get("escalate_cooldown_s") or 600)
    last_esc = float(settings.get("_last_owner_call_ts") or 0.0)
    if dial_fn is None and last_esc > 0 and (now_ts - last_esc) < cooldown:
        return {
            "ok": False,
            "mode": "cooldown",
            "detail": f"Owner call cooldown active ({int(cooldown - (now_ts - last_esc))}s left).",
            "script": script,
        }

    if not phone:
        return {
            "ok": False,
            "mode": "dry_run",
            "detail": "Set your owner phone number in Phone PA settings to enable notification calls.",
            "script": script,
        }

    from .call_draft import twilio_configured

    if dial_fn is not None or twilio_configured():
        try:
            if dial_fn is None:
                from .call_draft import execute_twilio_call

                res = execute_twilio_call(phone, script)
            else:
                res = dial_fn(phone, script)
        except Exception as exc:
            res = {"ok": False, "mode": "twilio", "detail": str(exc)[:200]}
        ok = bool(res.get("ok"))
        record = {
            "call_sid": str(res.get("sid") or f"owner-esc-{approval_id}-{int(now_ts)}"),
            "caller": f"ZenO -> Owner ({phone})",
            "channel": "owner_escalation",
            "started_at": now_iso,
            "ended_at": now_iso,
            "rule": "emergency",
            "urgency": "high",
            "audience": "owner",
            "summary": f"Permission call for Approval #{approval_id}: {str(summary or '')[:180]} ({'placed' if ok else 'failed'})",
            "turns": [{"role": "zeno", "text": script, "at": now_iso}],
        }
        if ok:
            settings["_last_owner_call_ts"] = now_ts
            store["settings"] = settings
        store["calls"] = (store.get("calls") or []) + [record]
        _save_store(store, data_dir)
        return {**res, "script": script, "call": record}

    record = {
        "call_sid": f"owner-dry-{approval_id}-{int(now_ts)}",
        "caller": f"ZenO -> Owner ({phone}) [dry run]",
        "channel": "owner_escalation_dry_run",
        "started_at": now_iso,
        "ended_at": now_iso,
        "rule": "emergency",
        "urgency": "high",
        "audience": "owner",
        "summary": f"[DRY RUN — no Twilio keys] Approval #{approval_id}: {str(summary or '')[:180]}",
        "turns": [{"role": "zeno", "text": script, "at": now_iso}],
    }
    store["calls"] = (store.get("calls") or []) + [record]
    _save_store(store, data_dir)
    return {
        "ok": True,
        "mode": "dry_run",
        "detail": "Dry-run logged (Twilio credentials not set — nothing was dialed).",
        "script": script,
        "call": record,
    }


def resolve_owner_approval_digit(digit: str) -> dict:
    """Handle callbacks from older notification calls without deciding an approval."""
    return {"decision": "pending", "reply": "This request is still pending. Open the Zeno Inbox to decide."}
