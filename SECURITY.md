# Security & responsible use

ZENO runs locally and talks to services *you* configure. Keep these rules:

- API keys live only in `config/keys.json` (git-ignored) or environment
  variables. Never commit them, never share the folder with keys filled in.
- **Approvals:** reversible/small actions (fetching, drafting, storing
  memory) run automatically. Publishing, price changes, sending messages,
  payments, and deletes always require your explicit approval in the queue.
- **Screen awareness** is on-demand or sampled on change; screenshots are
  processed and discarded (only OCR text / hashed thumbnails are kept in
  memory when you ask). Review what is on screen before asking it to look.
- **Account watching:** only add YouTube channels and public accounts you are
  entitled to follow. Instagram watching uses your own logged-in browser
  profile with conservative caps; automated access may violate a platform's
  terms — use at your own discretion and keep cadence human.
- Report vulnerabilities privately to the maintainer; do not open public
  issues with secrets or proof-of-concept exploits.

## Phone & Connect (LAN companion)

- The Connect gateway binds **one LAN address only** (never `0.0.0.0`) and
  the dashboard stays on `127.0.0.1` with a per-launch token. Treat the
  phone link as trusted-Wi-Fi-only: when TLS is unavailable (no OpenSSL on
  the PC) the gateway runs cleartext `ws://` and says so in its status.
- Pairing uses a **single-use, expiring QR code**; wrong guesses burn the
  code. Device tokens are stored only as SHA-256 digests, can expire, and
  are revocable per device from the PC (`forget`). The Android app stores
  its token in encrypted preferences.
- Phones are **chat-only by default** (`chat` tier). PC control from a
  phone (`control` tier) is granted on the PC, and every phone-originated
  command still queues as a normal **pending approval** — nothing runs on
  the phone until you approve it in Zeno. Approvals are bound to database
  rows (see `zeno/confirm.py`); a model-supplied "confirmed: yes" string
  never executes anything by itself.
- Phone chat rejects secret-bearing messages, is length-capped, and the
  gateway enforces message-size limits, Host pinning, and ping keepalive.
  Results from a phone are matched to the connected device, never to a
  device id supplied inside the message payload.
- The older ADB bridge (`zeno/phone.py`) is a separate, USB/debug-based
  path; direct ADB SMS is intentionally stubbed on modern Android — real
  sends go through the configured Telegram/SMTP/WhatsApp channels and
  remain approval-gated.
