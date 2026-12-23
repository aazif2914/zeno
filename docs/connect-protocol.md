# Zeno Connect protocol (v2)

Status: implemented in `zeno/connect/`. This document is the wire contract
the Android client, portal, and gateway are built against.

## Transport

- WebSocket (RFC 6455) over TCP, path `/connect`, default port **8767**.
- Bind: one LAN address only (RFC1918); never `0.0.0.0`. Loopback only when
  explicitly requested (`--loopback` / tests).
- TLS (`wss://`) when OpenSSL is available on the PC: a self-signed cert is
  generated into `<data>/connect-tls/`; its SHA-256 fingerprint travels in
  the pairing link and clients pin it. Otherwise cleartext `ws://` on the
  trusted LAN, labelled as such in gateway status.
- Keepalive: server sends WS ping frames after 60 s idle; clients must pong.
- Frames from clients must be masked. Max message 1 MB; control messages
  (everything except `result`) are capped at 64 KB.

## Envelope

Every message is one JSON object:

```json
{"type": "chat", "request_id": "r1", "ts": 0, "payload": { ... }}
```

`request_id` correlates `execute`→`result` and `chat`→`chat_reply`.
Unknown types and malformed payloads are rejected with an `error` frame.

## Message catalog

| Type | Direction | Payload | Notes |
|---|---|---|---|
| `hello` | PC → device | `{product, protocol, tls, fingerprint}` | Sent on connect |
| `pair` | device → PC | `{code, name}` | Only before auth; single-use code |
| `pair_ok` | PC → device | `{token, device_id, name, tier}` | Token shown once |
| `auth` | device → PC | `{token}` | Returning device |
| `auth_ok` | PC → device | `{device_id, name, tier}` | |
| `chat` | device → PC | `{text}` (1–1500 chars) | Secret-bearing text rejected |
| `chat_reply` | PC → device/device push | `{text}` | Also used for approved-command outcomes |
| `execute` | PC → device | `{action, params}` | Policy-checked before sending |
| `result` | device → PC | `{success, data, error}` | Matched by request_id **and** connection device |
| `ping`/`pong` | both | — | App-level (frame-level ping/pong also handled) |
| `disconnect` | device → PC | — | Revokes the device, then closes |
| `error` | PC → device | `{error}` | Human-readable |
| `status` | PC → device | `{ok}` | Acknowledgements |

Unauthenticated connections may only send `pair`/`auth`; anything else is
an error and the connection is closed.

## Pairing

1. PC (dashboard or `python -m zeno.connect`) generates a 24-char
   single-use code, TTL 180 s. Five wrong guesses burn the code.
2. QR/link payload: `ws(s)://<lan>:8767/connect#pair=<code>[&fp=<sha256-hex>]`.
   Browser portal link: `http(s)://<lan>:8767/mobile#pair=<code>`.
3. Device sends `pair`; PC consumes the code, mints a 32-byte token, stores
   only its SHA-256 digest with tier `chat`, replies `pair_ok`.
4. Devices may be forgotten/re-tiered from the PC; tokens may expire.

## Command policy (PC → phone)

Server-side, per device tier. The phone's declared capabilities are never
trusted for authorization.

| Tier | Allowed |
|---|---|
| `chat` | chat, ping, status only |
| `control` | read-class immediately (`get_device_info`, `get_battery`, `volume_get`); write/control-class only with PC approval (`launch_app`, `open_url`, `volume_set`, `flashlight_on/off`, `file_list`, `file_read`, `clipboard_get`, `ring_phone`, `media_control`, `ui_dump`) |
| `dangerous` | control plus destructive/privacy-invasive writes, PC approval still required (`file_write`, `file_delete`, `clipboard_set`, `ui_tap`, `ui_swipe`, `ui_type`, `capture_screen`, `take_photo`) |

Numeric params are coerced and bounded server-side (`volume_set.level` 0–100).
Phone-originated commands (parsed chat intents) always queue as pending
`connect_execute` approvals; execution happens only after PC approval,
and the outcome is pushed to the phone as a `chat_reply`.

## Portal

`GET /` and `GET /mobile` serve the zero-install browser portal
(`zeno/connect/portal.html`): pairs from the `#pair=` fragment, chats over
the same WebSocket, voice input via Web Speech where available, and answers
a small subset of `execute` actions (`get_battery`, `ring_phone`) honestly.

## Audit

The gateway keeps an in-memory audit ring (pairing, auth failures, tier
changes, executes, pushes, foreign-result rejections) exposed via
`gateway.audit_log()`; the dashboard is the only admin surface.
