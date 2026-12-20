"""Speak streamed sentences while a text-capable route is still replying."""
from __future__ import annotations

import logging
import re
import threading
import time
from contextvars import ContextVar
from queue import SimpleQueue

from .emotion import emotion_for
from .persona import is_persona_leak
from .private_text import mask_secrets

current_speech = ContextVar("current_early_speech", default=None)
_END = re.compile(r'(?<=[.!?])(?:["”’])?\s+')
_SPOKEN = re.compile(r"^[^\d<>\[\]{}@#*`]{12,240}$")
_ABBREVIATIONS = ("mr.", "ms.", "mrs.", "dr.", "vs.", "e.g.", "i.e.", "etc.")
_BLOCKED_WORDS = ("http", "transcript", "password", "api key")


def _feed_speakable(line: str) -> bool:
    return bool(
        _SPOKEN.fullmatch(line)
        and not line.lower().endswith(_ABBREVIATIONS)
        and not is_persona_leak(line)
        and mask_secrets(line) == line
        and not any(word in line.lower() for word in _BLOCKED_WORDS))


def _tail_speakable(line: str) -> bool:
    """Final-reply sentences only need the safety screens, not the
    streamed-speech shape rules (digits, short answers are fine here)."""
    return bool(
        line
        and not is_persona_leak(line)
        and mask_secrets(line) == line
        and not any(word in line.lower() for word in _BLOCKED_WORDS))


def _split_sentences(text: str) -> list[str]:
    parts: list[str] = []
    start = 0
    for match in _END.finditer(text or ""):
        parts.append(text[start:match.end()].strip())
        start = match.end()
    if text[start:].strip():
        parts.append(text[start:].strip())
    merged: list[str] = []
    for part in parts:
        if merged and merged[-1].lower().rstrip('"”’').endswith(_ABBREVIATIONS):
            merged[-1] = f"{merged[-1]} {part}"
        elif part:
            merged.append(part)
    return merged


def _strip_streamed_prefix(final: str, parts: list[str]) -> str | None:
    """Remove already-streamed sentences from the final reply, tolerating
    whitespace differences between the streamed and final text."""
    rest = final or ""
    for part in parts:
        pattern = r"\s+".join(re.escape(word) for word in part.split())
        match = re.match(rf"\s*(?:{pattern})\s*", rest)
        if not match:
            return None
        rest = rest[match.end():]
    return rest.strip()


class EarlySpeech:
    def __init__(self, brain, request: str):
        from .voice import playback_epoch

        self.epoch = playback_epoch()
        self.brain = brain
        self.delivery = emotion_for(request)
        self.buffer = ""
        self.first = ""
        self.streamed: list[str] = []
        self.thread = None
        self.queue: SimpleQueue = SimpleQueue()
        self._started = time.monotonic()
        self._feed_dead = False

    def _queue(self, line: str) -> None:
        if not self.first:
            self.first = line
            logging.getLogger(__name__).debug(
                "early speech first sentence queued after %.2fs",
                time.monotonic() - self._started)
        self.streamed.append(line)
        self.queue.put(line)
        if self.thread is None:
            self.thread = threading.Thread(
                target=self._play, name="zeno-early-reply", daemon=True)
            self.thread.start()

    def feed(self, chunk: str) -> None:
        if self._feed_dead or not chunk:
            return
        self.buffer += chunk
        if len(self.buffer) > 400:
            # One very long sentence with no boundary yet: stop streaming
            # speech for it; finish() will speak the remainder as tail.
            self._feed_dead = True
            return
        pos = 0
        while True:
            boundary = _END.search(self.buffer, pos)
            if not boundary:
                return
            line = self.buffer[:boundary.end()].strip()
            if line.lower().rstrip('"”’').endswith(_ABBREVIATIONS):
                pos = boundary.end()  # "Mr. Smith ..." — keep scanning.
                continue
            # Consume this sentence whether spoken or safely dropped, so
            # later valid sentences can still stream.
            self.buffer = self.buffer[boundary.end():]
            pos = 0
            if _feed_speakable(line):
                self._queue(line)

    def _play(self) -> None:
        from . import ears
        from .voice import playback_epoch

        if getattr(ears, "_REAL_SPEAK_REPLY", None) is ears._speak_reply and hasattr(ears, "_speak_stream_queue"):
            ears._speak_stream_queue(self.brain, self.queue, self.delivery, self.epoch)
            return
        while True:
            text = self.queue.get()
            if text is None or self.epoch != playback_epoch():
                return
            ears._speak_reply(self.brain, text, self.delivery)

    def finish(self, reply: str | None, wait: bool = False) -> bool:
        if self.thread is None:
            return False
        if reply is not None:
            final = reply.strip()
            tail = _strip_streamed_prefix(final, self.streamed)
            if tail is None:
                # The final grounding pass changed the answer; say the
                # corrected version (it replaces, not continues, the stream).
                tail = final
            for line in _split_sentences(mask_secrets(tail)):
                if _tail_speakable(line):
                    self.queue.put(line)
        self.queue.put(None)
        if wait:
            self.thread.join()
        self.thread = None
        return True
