"""One pending Inbox approval per authenticated outbound owner call."""
from __future__ import annotations

import os
import re
import secrets
import threading
import time
from dataclasses import dataclass
from urllib.parse import parse_qs, urlencode, urlsplit
from xml.sax.saxutils import escape, quoteattr

from . import call_draft, phone_pa

CALLBACK_PATH = "/twilio/approval-digit"
CALL_LIFETIME = 300


def callback_url() -> str:
    url = os.environ.get("ZENO_PHONE_APPROVAL_URL", "").strip()
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.path != CALLBACK_PATH
            or parsed.query or parsed.fragment or parsed.username is not None):
        return ""
    return url


@dataclass
class ApprovalCall:
    request: dict
    number: str
    account_sid: str
    expires_at: float
    call_sid: str = ""
    activity_id: int = 0


class PhoneApprovals:
    def __init__(self, brain):
        self.brain = brain
        self.calls: dict[str, ApprovalCall] = {}
        self.lock = threading.Lock()

    def start(self, approval_id: int) -> dict:
        url = callback_url()
        if not url or not call_draft.twilio_configured():
            return {"ok": False, "detail": "Configure Twilio and the HTTPS approval callback first."}
        settings = phone_pa.get_settings()
        try:
            number = call_draft._clean_phone(settings.get("owner_phone") or "")
        except ValueError:
            return {"ok": False, "detail": "Save your owner phone number in Phone PA first."}
        if not re.fullmatch(r"\+[1-9]\d{6,14}", number):
            return {"ok": False, "detail": "Save your owner number in international format, starting with +."}
        request = self.brain.memory.get_approval(approval_id)
        if not request or request["status"] != "pending":
            return {"ok": False, "detail": "That request is no longer pending."}
        if request["kind"] in ("tool_draft","tool_install","tool_forget","skill_run","desktop_sequence"):
            return {"ok": False, "detail": "Review desktop tasks on your PC."}

        ticket = secrets.token_urlsafe(24)
        account_sid = os.environ["TWILIO_ACCOUNT_SID"].strip()
        call = ApprovalCall(request, number, account_sid, time.monotonic() + CALL_LIFETIME)
        with self.lock:
            self.calls = {key: item for key, item in self.calls.items() if item.expires_at > time.monotonic()}
            if self.calls:
                return {"ok": False, "detail": "An owner approval call is already active. Try again after it ends or expires."}
            self.calls[ticket] = call
        action_url = f"{url}?{urlencode({'ticket': ticket})}"
        detail = " ".join(str(request["detail"]).split())[:220]
        prompt = (
            f"Hi, this is Zeno, your AI assistant. For approval number {approval_id}, "
            f"{detail}. Press 1 to approve this request or 2 to leave it pending."
        )
        twiml = (
            f'<Response><Gather input="dtmf" numDigits="1" timeout="12" method="POST" actionOnEmptyResult="true" '
            f'action={quoteattr(action_url)}><Say>{escape(prompt)}</Say></Gather>'
            "<Say>No response recorded. This request is still pending.</Say><Hangup/></Response>"
        )
        try:
            result = call_draft.execute_twilio_call(number, prompt, twiml=twiml)
        except Exception:
            result = {}
        sid = str(result.get("sid") or "")
        with self.lock:
            if not result.get("ok") or not re.fullmatch(r"CA[0-9a-fA-F]{32}", sid):
                self.calls.pop(ticket, None)
                return {"ok": False, "detail": "Twilio did not confirm the approval call. The request is still pending."}
            expires_at = time.time() + max(0, call.expires_at - time.monotonic())
            call.activity_id = self.brain.memory.record_phone_approval_call(approval_id, expires_at)
            call.call_sid = sid
        return {"ok": True, "detail": "Owner call queued. The request stays pending until you press 1."}

    def receive(self, query: str, raw: bytes, signature: str) -> tuple[int, str]:
        url = callback_url()
        try:
            params = parse_qs(raw.decode("utf-8"), keep_blank_values=True, max_num_fields=64)
        except (UnicodeDecodeError, ValueError):
            return 400, ""
        if (not url or any(len(values) != 1 for values in params.values())
                or not re.fullmatch(r"ticket=[A-Za-z0-9_-]{32}", query)):
            return 403, ""
        form = {name: values[0] for name, values in params.items()}
        if not phone_pa.verify_twilio_signature(f"{url}?{query}", form, signature):
            return 403, ""

        ticket = query.removeprefix("ticket=")
        with self.lock:
            call = self.calls.get(ticket)
            if call is None or call.expires_at <= time.monotonic():
                self.calls.pop(ticket, None)
                return 200, "This approval call is no longer active. Check the Zeno Inbox."
            if (not call.call_sid or form.get("CallSid") != call.call_sid
                    or form.get("To") != call.number or form.get("AccountSid") != call.account_sid):
                return 403, ""
            del self.calls[ticket]
        if form.get("Digits") != "1":
            stage = "held" if form.get("Digits") == "2" else "no_response"
            self.brain.memory.close_phone_approval_call(call.activity_id, stage)
            return 200, "No approval recorded. Check the Zeno Inbox."

        approval_id = call.request["id"]
        if not self.brain.memory.decide(approval_id, approve=True, expected=call.request,
                                        phone_call_id=call.activity_id):
            self.brain.memory.close_phone_approval_call(call.activity_id, "request_changed")
            return 200, "This request changed or was already decided. Check the Zeno Inbox."
        threading.Thread(target=self.brain._execute_approved, args=(approval_id,),
                         name=f"phone-approval-{approval_id}", daemon=True).start()
        return 200, "Approval recorded. Zeno is processing the request."
