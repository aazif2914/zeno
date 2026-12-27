"""Speak streamed sentences while a text-capable route is still replying."""
from __future__ import annotations

import logging
import re
import threading
import time
from contextvars import ContextVar, copy_context
from queue import SimpleQueue

from .emotion import emotion_for
from .persona import is_persona_leak
from .private_text import mask_secrets

current_speech = ContextVar("current_early_speech", default=None)
_END = re.compile(r'(?<=[.!?])(?:["”’])?\s+')
_CITE_RE = re.compile(r"\s*\[S\d+(?:\s*,\s*S\d+)*\]")
_MD_RE = re.compile(r"[*_`]+")
_SPOKEN = re.compile(r"^[^<>{}@]{4,280}$")
_ABBREVIATIONS = ("mr.", "ms.", "mrs.", "dr.", "vs.", "e.g.", "i.e.", "etc.")
_BLOCKED_WORDS = ("http://", "https://", "transcript", "password", "api key")


def _clean_for_stream(line: str) -> str:
    """Strip citations and light markdown so speech sounds natural and smooth."""
    from .private_text import hide_tool_markup

    cleaned = _CITE_RE.sub("", hide_tool_markup(mask_secrets(line or "")))
    cleaned = _MD_RE.sub("", cleaned)
    cleaned = re.sub(r"^\s*#{1,6}\s+", "", cleaned)
    cleaned = re.sub(r"^\s*[-•]\s+", "", cleaned)
    return " ".join(cleaned.split()).strip()


def _feed_speakable(line: str) -> bool:
    return bool(
        _SPOKEN.fullmatch(line)
        and not line.lower().endswith(_ABBREVIATIONS)
        and not is_persona_leak(line)
        and mask_secrets(line) == line
        and not any(word in line.lower() for word in _BLOCKED_WORDS))


def _tail_speakable(line: str) -> bool:
    """Final-reply sentences only need the safety screens."""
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
    whitespace, markdown, and citation-tag differences so nothing repeats."""
    rest = _clean_for_stream(final or "")
    for part in parts:
        cleaned_part = _clean_for_stream(part)
        if not cleaned_part:
            continue
        pattern = r"\s+".join(re.escape(word) for word in cleaned_part.split())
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
                target=copy_context().run, args=(self._play,), name="zeno-early-reply", daemon=True)
            self.thread.start()

    def feed(self, chunk: str) -> None:
        from .turn_lifecycle import checkpoint

        checkpoint()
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
            # Only stream a contiguous prefix. Skipping an unsafe or short
            # sentence here would cause finish() to replay later sentences.
            self.buffer = self.buffer[boundary.end():]
            pos = 0
            clean_line = _clean_for_stream(line)
            if _feed_speakable(clean_line):
                self._queue(clean_line)
            else:
                self._feed_dead = True
                return

    def _play(self) -> None:
        from . import ears
        from .voice import playback_epoch
        from .turn_lifecycle import current_turn

        turn = current_turn.get()
        if getattr(ears, "_REAL_SPEAK_REPLY", None) is ears._speak_reply and hasattr(ears, "_speak_stream_queue"):
            ears._speak_stream_queue(self.brain, self.queue, self.delivery, self.epoch)
            return
        while True:
            text = self.queue.get()
            if text is None or self.epoch != playback_epoch() or (turn and turn.cancelled.is_set()):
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
                clean_line = _clean_for_stream(line)
                if _tail_speakable(clean_line):
                    self.queue.put(clean_line)
        self.queue.put(None)
        if wait:
            self.thread.join()
        self.thread = None
        return True
