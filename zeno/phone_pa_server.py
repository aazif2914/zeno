"""Standalone always-on 24/7 Phone PA webhook server (zero GUI / zero pywebview).

Run on any Linux VPS, Fly.io, Railway, Render, or behind Tailscale Funnel:
    python -m zeno.phone_pa_server

Endpoints:
    GET  /health               -> {"ok": true, "live_ready": ...}
    POST /voice-pa/turn        -> Bearer-authenticated Vapi/Retell turn webhook
    POST /voice-pa/call-ended  -> Bearer-authenticated call finalizer
    POST /twilio/inbound       -> Twilio HMAC-SHA1 verified inbound TwiML greeting
    POST /twilio/turn          -> Twilio HMAC-SHA1 verified conversational loop
    POST /twilio/owner-digit   -> Verified legacy callback directs owners to the Inbox
"""
from __future__ import annotations

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from .phone_pa import (
    build_twiml_gather,
    end_call_session,
    greeting_line,
    handle_call_turn,
    readiness_status,
    resolve_owner_approval_digit,
    verify_bridge_token,
    verify_twilio_signature,
)


def _public_url(path: str) -> str:
    base = os.environ.get("ZENO_PUBLIC_URL", "").strip().rstrip("/")
    return f"{base}{path}" if base else path


class PhonePAHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args) -> None:
        return  # Keep logs clean and avoid leaking caller numbers/text.

    def _send(self, code: int, body: bytes | str, ctype: str = "application/json; charset=utf-8") -> None:
        raw = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _json(self, code: int, payload: dict) -> None:
        self._send(code, json.dumps(payload), "application/json; charset=utf-8")

    def _twiml(self, code: int, xml: str) -> None:
        self._send(code, xml, "text/xml; charset=utf-8")

    def _read_body(self) -> bytes:
        length = min(int(self.headers.get("Content-Length") or "0"), 1_000_000)
        return self.rfile.read(length) if length > 0 else b""

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path == "/health":
            self._json(200, {"ok": True, "service": "zeno-phone-pa", **readiness_status()})
            return
        self._json(404, {"error": "Not found"})

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        raw = self._read_body()

        # Path B: Vapi / Retell / custom voice bridge (Bearer token, fail-closed)
        if path in ("/voice-pa/turn", "/voice-pa/call-ended"):
            if not verify_bridge_token(self.headers.get("Authorization", "")):
                self._json(401, {"error": "Unauthorized voice bridge token."})
                return
            try:
                body = json.loads(raw.decode("utf-8") or "{}")
            except ValueError:
                self._json(400, {"error": "Invalid JSON."})
                return
            sid = str(body.get("call_sid") or body.get("callId") or "bridge-call")
            if path == "/voice-pa/call-ended":
                self._json(200, end_call_session(sid))
                return
            res = handle_call_turn(
                sid,
                str(body.get("text") or body.get("transcript") or ""),
                caller=str(body.get("caller") or body.get("from") or "Caller"),
                channel="voice_bridge",
            )
            self._json(200, res)
            return

        # Path A: Direct Twilio webhooks (HMAC-SHA1 X-Twilio-Signature, fail-closed)
        if path in ("/twilio/inbound", "/twilio/turn", "/twilio/owner-digit"):
            form = {k: v[0] for k, v in parse_qs(raw.decode("utf-8", errors="ignore")).items() if v}
            sig = self.headers.get("X-Twilio-Signature", "")
            full_url = _public_url(path)
            if not verify_twilio_signature(full_url, form, sig):
                self._json(401, {"error": "Invalid Twilio signature."})
                return
            if path == "/twilio/inbound":
                self._twiml(200, build_twiml_gather(greeting_line(), _public_url("/twilio/turn")))
                return
            if path == "/twilio/owner-digit":
                decision = resolve_owner_approval_digit(form.get("Digits", ""))
                self._twiml(200, build_twiml_gather(decision["reply"], "", end_call=True))
                return
            sid = form.get("CallSid", "twilio-call")
            speech = form.get("SpeechResult", "")
            res = handle_call_turn(sid, speech, caller=form.get("From", "Caller"), channel="twilio")
            self._twiml(200, build_twiml_gather(res["reply"], _public_url("/twilio/turn"), end_call=bool(res.get("end_call"))))
            return

        self._json(404, {"error": "Not found"})


def main() -> None:
    host = os.environ.get("ZENO_PA_HOST", "0.0.0.0")
    port = int(os.environ.get("ZENO_PA_PORT", "8088"))
    srv = ThreadingHTTPServer((host, port), PhonePAHandler)
    print(f"ZenO 24/7 Phone PA listening on http://{host}:{port} (health: /health)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
