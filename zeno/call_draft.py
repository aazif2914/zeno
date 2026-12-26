"""Approval-gated outbound call script builder (dry-run by default).

Prepares a polite, brisk external phone script and saves it locally inside
``data/calls/``. Never places a real phone call automatically — real dialing
requires explicit approval and configured Twilio credentials.
"""
from __future__ import annotations

import datetime
import json
import os
import re
from pathlib import Path


def _clean_phone(raw: str) -> str:
    cleaned = re.sub(r"[^\d+]", "", (raw or "").strip())
    digits = re.sub(r"\D", "", cleaned)
    if len(digits) < 7 or len(digits) > 15:
        raise ValueError("Please provide a valid phone number (7 to 15 digits).")
    return cleaned


def _slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (text or "call").lower()).strip("-")
    return (s or "call")[:32]


def twilio_configured() -> bool:
    """True only when Twilio credentials and sender number are set in env."""
    return bool(
        os.environ.get("TWILIO_ACCOUNT_SID", "").strip()
        and os.environ.get("TWILIO_AUTH_TOKEN", "").strip()
        and os.environ.get("TWILIO_FROM_NUMBER", "").strip()
    )


def draft_call(
    number_raw: str,
    goal: str,
    *,
    out_dir: Path | None = None,
    caller_label: str = "",
    contact_type: str = "customer",
) -> dict:
    """Draft a natural, polite outbound call script and save a local dry-run log."""
    from .brand_profile import load_brand_profile

    bp = load_brand_profile()
    if not caller_label:
        org = str(bp.get("org_name") or "").strip()
        caller_label = (
            f"Zeno, helping out at {org}"
            if org
            else "Zeno, calling for my boss"
        )
    phone = _clean_phone(number_raw)
    objective = (goal or "").strip()[:300]
    if not objective:
        raise ValueError("Please specify the goal for the call.")

    esc_rule = str(bp.get("escalation_rule") or "").strip()
    ctype = (contact_type or "customer").strip().lower()
    if ctype == "friend":
        script = (
            f"Hey, it's {caller_label} — just calling quickly to ask: {objective}. "
            "No rush, let me know what works and I'll pass it straight back."
        )
    elif ctype == "restaurant":
        script = (
            f"Hi there, I'm {caller_label}. Got a quick second? "
            f"I'd like to {objective}. Whatever works best on your end — "
            "if a different time is open, I'll double-check with my boss and call right back."
        )
    else:
        script = (
            f"Hi, this is {caller_label}. Do you have a quick moment? "
            f"I wanted to check in to {objective}. "
            "If anything needs adjusting, I'll confirm with my boss and get right back to you. "
            "Appreciate your time."
        )
    if esc_rule:
        note_esc = f"Guardrail: {esc_rule}"
    else:
        note_esc = ""
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    live_ready = twilio_configured()
    payload = {
        "id": f"CALL-{stamp}",
        "number": phone,
        "goal": objective,
        "script": script,
        "status": "pending_approval",
        "mode": "twilio_ready" if live_ready else "dry_run",
        "created_at": datetime.datetime.now().isoformat(timespec="seconds"),
    }

    saved_path = ""
    if out_dir is not None:
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / f"{payload['id']}-{_slug(objective)}.json"
        path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        saved_path = str(path)

    note = (
        "Twilio keys detected — still held in draft until you approve."
        if live_ready
        else "Dry-run mode (no Twilio keys configured — nothing was dialed)."
    )
    text = (
        f"Call script drafted for {phone}\n"
        f"Goal: {objective}\n"
        f"Script: {script}\n"
        + (f"{note_esc}\n" if note_esc else "")
        + f"{note}"
    )
    if saved_path:
        text += f"\nSaved: {saved_path}"

    return {
        "ok": True,
        **payload,
        "path": saved_path,
        "text": text,
    }


def execute_twilio_call(number_raw: str, script: str, *, timeout: float = 15.0,
                        twiml: str | None = None) -> dict:
    """Place a real outbound call via Twilio REST API (approval-gated by caller).

    Returns an honest error if Twilio credentials are missing — never fakes a call.
    """
    import requests
    from xml.sax.saxutils import escape as xml_escape

    phone = _clean_phone(number_raw)
    if not twilio_configured():
        return {
            "ok": False,
            "mode": "dry_run",
            "detail": (
                "Twilio credentials are not set. Add TWILIO_ACCOUNT_SID, "
                "TWILIO_AUTH_TOKEN, and TWILIO_FROM_NUMBER to enable real dialing."
            ),
        }
    sid = os.environ["TWILIO_ACCOUNT_SID"].strip()
    token = os.environ["TWILIO_AUTH_TOKEN"].strip()
    from_num = os.environ["TWILIO_FROM_NUMBER"].strip()
    if twiml is None:
        twiml = f"<Response><Say>{xml_escape((script or '').strip()[:1000])}</Say></Response>"
    url = f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Calls.json"
    try:
        resp = requests.post(
            url,
            data={"To": phone, "From": from_num, "Twiml": twiml},
            auth=(sid, token),
            timeout=timeout,
        )
        data = resp.json() if resp.content else {}
        if resp.status_code not in (200, 201):
            return {
                "ok": False,
                "mode": "twilio",
                "detail": str(data.get("message") or f"Twilio HTTP {resp.status_code}")[:240],
            }
        return {
            "ok": True,
            "mode": "twilio",
            "sid": data.get("sid", ""),
            "status": data.get("status", "queued"),
            "to": phone,
            "text": f"Call queued via Twilio to {phone} (SID: {data.get('sid', 'unknown')}, status: {data.get('status', 'queued')}).",
        }
    except Exception as exc:
        return {"ok": False, "mode": "twilio", "detail": str(exc)[:240]}
