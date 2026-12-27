# ZenO 24/7 Phone PA — Deployment Guide

ZenO's Phone PA (`zeno/phone_pa.py`) supports three modes:

1. **Local Simulator (ready today, $0):** Test multi-turn caller conversations inside **Team & Services → Phone PA (24/7 Answering)**.
2. **Path B — Vapi / Retell Voice Bridge (fastest ~500–800 ms human latency):** Let Vapi or Retell handle real-time PSTN audio while calling ZenO for business rules, persona registers, triage, and call logging:
   - `POST https://<your-host>/api/voice-pa/turn`
   - `POST https://<your-host>/api/voice-pa/call-ended`
   - Header: `Authorization: Bearer <ZENO_VOICE_PA_SECRET>`
3. **Path A — Direct Twilio:** Use `verify_twilio_signature()` (HMAC-SHA1) + `build_twiml_gather()` to connect a Twilio phone number directly.

## Required Environment Variables (Live Calling)
```powershell
setx ZENO_VOICE_PA_SECRET "<long-random-secret>"
setx ZENO_PUBLIC_URL "https://your-host.example.com"
setx TWILIO_ACCOUNT_SID "AC..."
setx TWILIO_AUTH_TOKEN "..."
setx TWILIO_FROM_NUMBER "+1..."
```

## Making It Truly 24/7 (Even When Your Laptop Is Closed)
A sleeping Windows laptop cannot answer phone calls. Pick either:
- **Free temporary testing (laptop awake):** `tailscale funnel` pointing to ZenO's local port.
- **Real 24/7 uptime:** Run ZenO on a small always-on Linux VPS (~$5–6/mo) behind HTTPS (Caddy/nginx) with `ZENO_VOICE_PA_SECRET` set.

## Approve an Inbox request by phone

1. Save your own phone number in **Team & Bots → Phone PA**, in international format with a leading `+`. Set the Twilio account SID, auth token and sender number on the machine running the Zeno workspace that owns the request.
2. Set `ZENO_PHONE_APPROVAL_URL` to a public HTTPS URL ending exactly in `/twilio/approval-digit`. For the Windows desktop app, set `ZENO_PHONE_APPROVAL_PORT` to a free local port, such as `8766`, and restart Zeno. Configure your HTTPS proxy to forward only `POST /twilio/approval-digit`, including the original query string and Twilio signature, to that loopback port. Keep the dashboard and its other routes private.
3. In **Inbox**, select **Call me** on the pending request you want to review. Press **1** to record approval and start the same action the desktop Inbox would run. Press **2** to leave the request pending. **Phone PA Approvals** shows when the call was queued, when approval was received, and the action result. If the call expires or you leave it pending, the request remains in Approvals.

The callback requires a valid Twilio signature and must match the outbound call, owner number, account and exact pending request. A call expires after five minutes and can be used once. If Zeno restarts before the callback arrives, request a new call from the Inbox. Keep the workspace awake and reachable throughout the call. The standalone inbound Phone PA server can run elsewhere, but approval callbacks must reach the workspace that owns the request.

## Safety Guarantees Built In
- Always discloses ZenO is the owner's AI assistant at the start of every call.
- Refuses to commit prices, discounts, refunds, or confirmed bookings.
- Fail-closed webhook auth (returns `401` if `ZENO_VOICE_PA_SECRET` is unset).
