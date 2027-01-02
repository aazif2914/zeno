"""Discord bot (optional): answers messages through the Brain.

Needs the optional `discord.py` package and a bot token (DISCORD_BOT_TOKEN
env or `discord.token` in config.json). Without either, status() reports
honestly and nothing runs.
"""
from __future__ import annotations

import importlib.util
import os
import threading
import time

_bot_lock = threading.Lock()
_bot_state = "Stopped"

from .config import load_settings


def _token() -> str:
    cfg = load_settings().get("discord") or {}
    return cfg.get("token") or os.environ.get("DISCORD_BOT_TOKEN") or ""


def discord_status() -> dict:
    return {"installed": importlib.util.find_spec("discord") is not None,
            "configured": bool(_token()), "runtime": _bot_state,
            "detail": ("Unverified · bot token saved." if _token() else
                       "no bot token — set DISCORD_BOT_TOKEN or discord.token in config/config.json")}


def servers():
    import requests
    token = _token()
    if not token:
        raise ValueError("Discord isn't configured.")
    response = requests.get("https://discord.com/api/v10/users/@me/guilds",
                            params={"limit": 10}, timeout=8, allow_redirects=False,
                            headers={"Authorization": f"Bot {token}"})
    rows = response.json() if response.status_code == 200 else None
    if not isinstance(rows, list):
        raise ValueError("Discord server list unavailable.")
    return rows


def test_discord_connection() -> dict:
    import requests

    token = _token()
    if not token:
        return {"ok": False, "detail": "Needs setup · add a Discord bot token."}
    try:
        response = requests.get("https://discord.com/api/v10/users/@me",
                                headers={"Authorization": f"Bot {token}"}, timeout=8,
                                allow_redirects=False)
        if response.status_code == 200 and response.json().get("bot") is True:
            return {"ok": True, "detail": "Discord accepted the bot token."}
        return {"ok": False, "detail": f"Unverified · Discord returned HTTP {response.status_code}."}
    except (requests.RequestException, AttributeError, ValueError):
        return {"ok": False, "detail": "Unverified · unable to contact Discord."}


def guild_decision(*, author_id, allowed, mentioned, direct_question,
                   turns_since_bot, last_was_bot, text):
    """Decide how a guild message is handled: respond / refuse / ignore.

    Anyone may @mention the bot, but only allowlisted owners get answers;
    strangers get one polite refusal (rate-limited by the caller), never
    model access. Owner messages without a mention still pass the shared
    group speak policy (see zeno.groups.decide_speak).
    """
    if not mentioned:
        if str(author_id) not in allowed:
            return "ignore", "stranger_unmentioned"
        from .groups import decide_speak
        speak, reason = decide_speak(
            mentioned=False, direct_question=bool(direct_question),
            turns_since_agent=int(turns_since_bot or 0),
            last_was_agent=bool(last_was_bot),
            has_value_hint=bool(direct_question) or len(text or "") >= 40)
        return ("respond", reason) if speak else ("ignore", reason)
    if str(author_id) not in allowed:
        return "refuse", "not_allowlisted"
    return "respond", "mentioned"


def start_bot(brain) -> dict:
    """Start the bot on a daemon thread. Returns honest status immediately."""
    if importlib.util.find_spec("discord") is None:
        return {"ok": False, "detail": "discord.py not installed — pip install discord.py"}
    token = _token()
    if not token:
        return {"ok": False, "detail": discord_status()["detail"]}
    raw_ids = (load_settings().get("discord") or {}).get("owner_ids")
    allowed = {str(value) for value in raw_ids if str(value).isdigit()} if isinstance(raw_ids, list) else set()
    if not allowed:
        return {"ok": False, "detail": "Set discord.owner_ids before starting the bot."}

    global _bot_state
    with _bot_lock:
        if _bot_state in ("Starting", "Online"):
            return {"ok": True, "detail": f"Discord bot: {_bot_state.lower()}."}
        _bot_state = "Starting"

    import discord

    def _run():

        # Guild replies need the privileged Message Content intent enabled
        # for the bot in the Discord developer portal.
        intents = discord.Intents.none()
        intents.dm_messages = True
        intents.guilds = True
        intents.messages = True
        intents.message_content = True
        client = discord.Client(intents=intents)
        _chan_state: dict[int, dict] = {}
        _refused_at: dict[tuple[int, str], float] = {}

        @client.event
        async def on_ready():
            _bot_state_update("Online")

        @client.event
        async def on_message(message):
            from .conversation import private_input
            from .group_runtime import _direct_question

            if message.author == client.user or getattr(message.author, "bot", False):
                return
            text = message.content or ""
            if message.guild is None:
                # DM: allowlisted owners only, unchanged behaviour.
                if str(message.author.id) not in allowed or private_input(text):
                    return
                try:
                    reply = brain.chat(text)
                except Exception:
                    reply = "The model could not respond."
                await message.channel.send(
                    reply[:1900], allowed_mentions=discord.AllowedMentions.none())
                return

            # Guild: mention-first, allowlist-gated, speak-policy for the rest.
            author_id = str(message.author.id)
            mentioned = bool(client.user and client.user in message.mentions)
            content = (text.replace(client.user.mention, "").strip()
                       if client.user else text.strip())
            st = _chan_state.setdefault(message.channel.id,
                                         {"since": 0, "ever_spoke": False})
            decision, _reason = guild_decision(
                author_id=author_id, allowed=allowed, mentioned=mentioned,
                direct_question=_direct_question(content or text),
                turns_since_bot=st["since"],
                last_was_bot=st["ever_spoke"] and st["since"] == 0,
                text=content or text)
            st["since"] += 1
            if decision == "ignore":
                return
            if decision == "refuse":
                key = (message.channel.id, author_id)
                now = time.monotonic()
                if now - _refused_at.get(key, 0.0) >= 60:
                    _refused_at[key] = now
                    await message.channel.send(
                        "I only take commands from my owner in this server.",
                        allowed_mentions=discord.AllowedMentions.none())
                return
            if private_input(content):
                return
            try:
                reply = brain.chat(content or text)
            except Exception:
                reply = "The model could not respond."
            st["since"] = 0
            st["ever_spoke"] = True
            await message.channel.send(
                reply[:1900], allowed_mentions=discord.AllowedMentions.none())

        try:
            client.run(token)
        except Exception:
            _bot_state_update("Couldn’t connect")
        else:
            _bot_state_update("Stopped")

    threading.Thread(target=_run, daemon=True, name="zeno-discord").start()
    return {"ok": True, "detail": "Starting the Discord bot. Wait for it to come online."}


def _bot_state_update(state: str) -> None:
    global _bot_state
    with _bot_lock:
        _bot_state = state
