"""Telegram bot (optional): owner-allowlisted chat via the Brain.

Long-polling only (no public webhook URL needed). DMs answer allowlisted
owners only. Group chats reuse the Discord guild policy: strangers are
ignored (or refused once when mentioning the bot), owners are answered on
mention / direct question / added value and otherwise left in peace.
Token via TELEGRAM_BOT_TOKEN env or telegram.bot_token in config.json;
owners via telegram.owner_ids (numeric Telegram user ids). Note: in groups
with Bot Privacy mode on, the bot only receives mentioned messages.
"""
from __future__ import annotations

import os
import threading
import time

from .config import load_settings

_state = "Stopped"
_state_lock = threading.Lock()
_stop = threading.Event()


def _cfg() -> dict:
    return load_settings().get("telegram") or {}


def _token() -> str:
    return str(_cfg().get("bot_token") or os.environ.get("TELEGRAM_BOT_TOKEN") or "")


def _owners() -> set[str]:
    raw = _cfg().get("owner_ids")
    return {str(v) for v in raw if str(v).isdigit()} if isinstance(raw, list) else set()


def telegram_status() -> dict:
    return {"configured": bool(_token()), "allowed_owners": len(_owners()),
            "runtime": _state,
            "detail": ("Long-polling bot." if _token() else
                       "no bot token — set TELEGRAM_BOT_TOKEN or telegram.bot_token")}


def parse_update(update: dict, bot_username: str = "") -> dict | None:
    message = (update or {}).get("message") or {}
    chat = message.get("chat") or {}
    sender = message.get("from") or {}
    text = message.get("text") or ""
    mentioned = False
    for entity in message.get("entities") or []:
        if entity.get("type") == "mention":
            start, length = int(entity.get("offset") or 0), int(entity.get("length") or 0)
            if text[start:start + length].lower() == f"@{bot_username}".lower() and bot_username:
                mentioned = True
    if bot_username and f"@{bot_username}".lower() in text.lower():
        mentioned = True
    return {"chat_id": chat.get("id"), "chat_type": str(chat.get("type") or "private"),
            "author_id": str(sender.get("id") or ""), "text": text,
            "mentioned": mentioned}


def handle_text(brain, parsed: dict, state: dict) -> str | None:
    """Decide + answer one parsed message. Returns reply text or None."""
    from .conversation import private_input
    from .discord_bot import guild_decision
    from .group_runtime import _direct_question

    text = parsed.get("text") or ""
    chat_id = parsed.get("chat_id")
    if parsed.get("chat_type") == "private":
        if parsed.get("author_id") not in _owners() or private_input(text):
            return None
        try:
            return str(brain.chat(text) or "")[:4000] or None
        except Exception:
            return "The model could not respond."

    content = text
    if parsed.get("bot_username"):
        content = text.replace(f"@{parsed['bot_username']}", "").strip()
    st = state.setdefault(chat_id, {"since": 0, "ever_spoke": False, "refused_at": 0.0})
    decision, _reason = guild_decision(
        author_id=parsed.get("author_id"), allowed=_owners(),
        mentioned=bool(parsed.get("mentioned")),
        direct_question=_direct_question(content or text),
        turns_since_bot=st["since"],
        last_was_bot=st["ever_spoke"] and st["since"] == 0,
        text=content or text)
    st["since"] += 1
    if decision == "ignore":
        return None
    if decision == "refuse":
        now = time.monotonic()
        if now - st.get("refused_at", 0.0) < 60:
            return None
        st["refused_at"] = now
        return "I only take commands from my owner in this group."
    if private_input(content):
        return None
    try:
        reply = str(brain.chat(content or text) or "")
    except Exception:
        reply = "The model could not respond."
    st["since"] = 0
    st["ever_spoke"] = True
    return reply[:4000] or None


def _api(token: str, method: str, payload: dict, timeout: float = 35):
    import requests
    resp = requests.post(f"https://api.telegram.org/bot{token}/{method}",
                         json=payload, timeout=timeout)
    resp.raise_for_status()
    return resp.json()


def _poll_loop(brain, token: str) -> None:
    global _state
    state: dict = {}
    offset = 0
    bot_username = ""
    try:
        me = _api(token, "getMe", {}, timeout=10)
        bot_username = str((me.get("result") or {}).get("username") or "")
    except Exception:
        pass
    _state = "Online"
    while not _stop.is_set():
        try:
            data = _api(token, "getUpdates",
                        {"offset": offset, "timeout": 30,
                         "allowed_updates": ["message"]})
        except Exception:
            _stop.wait(5)
            continue
        for update in data.get("result") or []:
            offset = int(update.get("update_id") or offset) + 1
            parsed = parse_update(update, bot_username)
            if not parsed or parsed.get("chat_id") is None:
                continue
            parsed["bot_username"] = bot_username
            reply = handle_text(brain, parsed, state)
            if reply:
                try:
                    _api(token, "sendMessage",
                         {"chat_id": parsed["chat_id"], "text": reply}, timeout=10)
                except Exception:
                    pass
    _state = "Stopped"


def start_telegram_bot(brain) -> dict:
    token = _token()
    if not token:
        return {"ok": False, "detail": telegram_status()["detail"]}
    if not _owners():
        return {"ok": False, "detail": "Set telegram.owner_ids before starting the bot."}
    global _state
    with _state_lock:
        if _state in ("Starting", "Online"):
            return {"ok": True, "detail": f"Telegram bot: {_state.lower()}."}
        _state = "Starting"
    _stop.clear()
    threading.Thread(target=_poll_loop, args=(brain, token),
                     daemon=True, name="zeno-telegram").start()
    return {"ok": True, "detail": "Starting the Telegram bot (long-polling)."}


def stop_telegram_bot() -> None:
    _stop.set()
