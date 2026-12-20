"""The local conversation shared by the dashboard, terminal and voice."""
from __future__ import annotations

import logging
import re
import sqlite3
import threading
import time
from contextvars import ContextVar
from pathlib import PurePath

_lock = threading.Lock()
_active_turns = 0
active_thread = ContextVar("active_thread", default=0)
ATTACHMENT_TYPES = {".txt", ".md", ".csv", ".log", ".json"}
ATTACHMENT_LIMIT = 48_000


def text_attachments(items: object) -> list[dict]:
    """Validate text the user selected in the dashboard. Never open a server path."""
    if not isinstance(items, list) or len(items) > 3:
        raise ValueError("Choose up to three text files.")
    result = []
    total = 0
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("Invalid attachment.")
        name, text = item.get("name"), item.get("text")
        if (not isinstance(name, str) or not 1 <= len(name) <= 160
                or any(ch in name for ch in "/\\") or not name.isprintable()
                or PurePath(name).suffix.lower() not in ATTACHMENT_TYPES):
            raise ValueError("Use a TXT, MD, CSV, LOG, or JSON file.")
        if not isinstance(text, str) or not text.strip() or "\x00" in text:
            raise ValueError("Choose a non-empty UTF-8 text file.")
        total += len(text.encode("utf-8"))
        if total > ATTACHMENT_LIMIT:
            raise ValueError("Attachments must total 48 KB or less.")
        result.append({"name": name, "text": text})
    return result


def is_thinking() -> bool:
    with _lock:
        return _active_turns > 0


_CREDENTIAL = re.compile(r"^(keys\s+set(?:\s+\S+)?|vault\s+(?:set|unlock))\b(?:\s+(.*))?$",
                         re.IGNORECASE | re.DOTALL)
_AUTOMATION = re.compile(r"^(?:schedule\b|when\b.*?\bthen\b)", re.IGNORECASE | re.DOTALL)
_NESTED_CREDENTIAL = re.compile(r"\b(?:keys\s+set|vault\s+(?:set|unlock))\b", re.IGNORECASE)


def private_command(text: str):
    from .ears import strip_leading_wake_word

    return _CREDENTIAL.match(strip_leading_wake_word(text.strip())[1])


def _sensitive_command(text: str):
    from .ears import strip_leading_wake_word

    _, command = strip_leading_wake_word(text.strip())
    match = _CREDENTIAL.match(command)
    if match:
        return match
    if _AUTOMATION.match(command):
        nested = _NESTED_CREDENTIAL.search(command)
        if nested:
            return _CREDENTIAL.match(command[nested.start():])
    return None


def private_input(text: str) -> bool:
    return bool(_sensitive_command(text))


def redact_command(text: str) -> str:
    match = _sensitive_command(text)
    return match[1] + " [redacted]" if match else text


def redact_reply(text: str, reply: str) -> str:
    match = _sensitive_command(text)
    secret = match[2] if match else None
    if secret and secret != "[redacted]":
        return reply.replace(secret, "[redacted]")
    return reply


def run_turn(brain, text: str, channel: str, *, thread_id: int | None = None,
             attachments: list[dict] | None = None, early_voice: bool = False, wait_for_speech: bool = False) -> dict:
    global _active_turns
    text = text.strip()
    private = private_input(text)
    if thread_id is None:
        from .memory import Memory

        thread_id = brain.memory.active_conversation() if isinstance(brain.memory, Memory) else 0
    with _lock:
        _active_turns += 1
    token = active_thread.set(thread_id)
    from .speech_stream import EarlySpeech, current_speech

    _started = time.perf_counter()
    delivery_stream = None
    speech_token = current_speech.set(None)
    try:
        if early_voice and not private and not attachments:
            from .config import interaction_settings
            from .ears import _should_speak

            if interaction_settings()["early_speech"] and _should_speak(brain):
                delivery_stream = EarlySpeech(brain, text)
                current_speech.set(delivery_stream)

        from .actions import ActionResult, action_result, requires_local_review
        from .ears import strip_leading_wake_word
        from .persona import companion_detail

        _, command = strip_leading_wake_word(text)
        detail = companion_detail(command) if not private and not attachments else None
        from .memory import Memory

        if channel == "voice" and (private or requires_local_review(command)):
            reply = ActionResult("Use the dashboard to review approvals or manage credentials.", "failed")
        elif attachments and private:
            reply = ActionResult("Use Connections to manage credentials. The files weren’t sent.", "failed")
        elif detail and isinstance(brain.memory, Memory):
            topic, value = detail
            brain.memory.save_companion_detail(topic, value)
            if topic in ("goal", "current project"):
                reply = ActionResult(f"I’ll remember your {topic} — {value}.", "done")
            elif topic == "name":
                reply = ActionResult(f"I’ll remember, {value}.", "done")
            else:
                reply = ActionResult(f"Got it. I’ve saved your preference for {value}.", "done")
        elif attachments:
            reply = action_result(brain.chat(text, attachments=attachments))
        else:
            reply = action_result(brain.handle(text))
        outcome = reply.status
        approval_id = reply.approval_id
        reply = redact_reply(text, reply)
        names = [item["name"] for item in attachments or []] if not private else []
        turn = {"text": "" if private else text, "reply": reply, "channel": channel,
                "thread_id": thread_id, "attachment_names": names,
                "brain_ms": round((time.perf_counter() - _started) * 1000)}
        # Remember the channel so voice-only learning (wake variants,
        # voiceprint gate) can tell spoken turns from typed ones.
        try:
            brain._turn_channel = channel
        except Exception:
            pass
        if delivery_stream and delivery_stream.finish(reply, wait=wait_for_speech):
            turn["spoken_early"] = True
        if channel in ("text", "voice") and not private:
            from .emotion import emotion_for

            _state = None
            try:
                _load = getattr(brain, "_load_emotion_state", None)
                _candidate = _load() if callable(_load) else None
                # Duck-typed test doubles may hand back non-dicts; only a
                # real mood dict participates (also avoids stray clock use).
                _state = _candidate if isinstance(_candidate, dict) else None
            except Exception:
                _state = None
            _emotion = emotion_for(text, reply, state=_state)
            turn["delivery"] = _emotion
            turn["emotion"] = _emotion
        if outcome:
            turn.update(status=outcome, approval_id=approval_id)
        if text and not private:
            try:
                turn["id"] = brain.memory.save_turn(text, reply, channel, thread_id=thread_id,
                                                   status=outcome or "", approval_id=approval_id,
                                                   attachment_names=names)
            except sqlite3.Error:
                # The command may already have taken effect. Keep its reply.
                logging.getLogger(__name__).exception("Unable to save conversation turn")
                turn["history_warning"] = "This exchange couldn’t be saved."
            if channel in ("text", "voice") and isinstance(brain.memory, Memory):
                try:
                    from .persona import extract_user_facts

                    for fact in extract_user_facts(text):
                        brain.memory.remember(fact, source=f"chat #{thread_id}", topic="user-profile")
                except Exception:
                    pass
                from .second_brain import SecondBrain

                sb = getattr(brain, "second_brain", None)
                if isinstance(sb, SecondBrain):
                    learned = []
                    try:
                        learned = sb.auto_learn_from_turn(text, reply, source=f"chat #{thread_id}")
                        if isinstance(learned, list) and learned:
                            turn["second_brain_saved"] = learned
                    except Exception:
                        pass
                    if not learned and len(text) >= 28:
                        try:
                            from .config import interaction_settings
                            if interaction_settings().get("second_brain_ai_learn", False):
                                threading.Thread(
                                    target=sb.ai_extract_from_turn,
                                    args=(text, reply),
                                    kwargs={"source": f"chat #{thread_id}"},
                                    name="zeno-sb-ai-learn",
                                    daemon=True,
                                ).start()
                        except Exception:
                            pass
        return turn
    finally:
        if delivery_stream:
            delivery_stream.finish(None)
        current_speech.reset(speech_token)
        active_thread.reset(token)
        with _lock:
            _active_turns -= 1
