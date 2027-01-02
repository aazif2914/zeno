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
_ABBREVIATIONS = (
    "mr.", "ms.", "mrs.", "dr.", "vs.", "e.g.", "i.e.", "etc.",
    "a.m.", "p.m.", "sr.", "jr.", "st.",
)
_ABBREV_END_RE = re.compile(
    r"(?:^|[\s(\"'“‘])(?:" + "|".join(re.escape(a) for a in _ABBREVIATIONS) + r")$",
    re.I,
)
_NO_ABBREV_RE = re.compile(r"(?:^|[\s(\"'“‘])no\.$", re.I)
_BLOCKED_WORDS = ("http://", "https://", "transcript", "password", "api key")


def ends_with_abbreviation(text: str, next_text: str = "") -> bool:
    """True when text ends with a whole-word abbreviation token."""
    head = (text or "").strip().rstrip('"”’')
    if _ABBREV_END_RE.search(head):
        return True
    if next_text and _NO_ABBREV_RE.search(head) and re.match(r"\s*\d", next_text):
        return True
    return False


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
        and not ends_with_abbreviation(line)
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
        if merged and ends_with_abbreviation(merged[-1], part):
            merged[-1] = f"{merged[-1]} {part}"
        elif part:
            merged.append(part)
    return merged


def _strip_streamed_prefix(final: str, parts: list[str]) -> str | None:
    """Remove already-streamed sentences from the final reply, tolerating
    whitespace, markdown, and citation-tag differences so nothing repeats."""
    rest = _clean_for_stream(final or "")
    for index, part in enumerate(parts):
        cleaned_part = _clean_for_stream(part)
        if not cleaned_part:
            continue
        pattern = r"\s+".join(re.escape(word) for word in cleaned_part.split())
        match = re.match(rf"\s*(?:{pattern})(?=\s|$)\s*", rest)
        if not match:
            # A later sentence was corrected. Keep the unchanged opening silent.
            return "Correction, " + rest.strip() if index and rest.strip() else None
        rest = rest[match.end():]
    return rest.strip()


class EarlySpeech:
    def __init__(self, brain, request: str):
        from .voice import playback_epoch

        self.epoch = playback_epoch()
        self.brain = brain
        self.delivery = emotion_for(request)
        self.request = request
        self.buffer = ""
        self.first = ""
        self.streamed: list[str] = []
        self.thread = None
        self.queue: SimpleQueue = SimpleQueue()
        self._started = time.monotonic()
        self._feed_dead = False

    def _queue(self, line: str) -> None:
        if self.streamed and self.streamed[-1] == line and not re.search(
            r"\b(?:quote|repeat|verbatim|echo|recite)\b", self.request, re.I
        ):
            # Account for both generated sentences when reconciling the final text.
            self.streamed.append(line)
            return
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
            tail_buf = self.buffer[boundary.end():]
            if ends_with_abbreviation(line, tail_buf) or (
                _NO_ABBREV_RE.search(line.rstrip('"”’')) and not tail_buf.strip()
            ):
                pos = boundary.end()  # "Mr. Smith ..." or trailing "No." awaiting next chunk.
                continue
            # Only stream a contiguous prefix. Skipping an unsafe or short
            # sentence here would cause finish() to replay later sentences.
            self.buffer = self.buffer[boundary.end():]
            pos = 0
            clean_line = _clean_for_stream(line)
            from .dialogue import echo_boundary, without_opening
            if not self.streamed and clean_line and not without_opening(self.request, clean_line, streaming=True):
                continue
            if not self.streamed and echo_boundary(self.request, clean_line + "\n"):
                # Wait for the grounded answer so it cannot be spoken twice.
                self._feed_dead = True
                return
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
            from .dialogue import without_opening
            final = without_opening(self.request, reply.strip())
            tail = _strip_streamed_prefix(final, self.streamed)
            if tail is None:
                # The final grounding pass changed the answer; say the
                # corrected version (it replaces, not continues, the stream).
                tail = final
            previous = self.streamed[-1] if self.streamed else ""
            for line in _split_sentences(mask_secrets(tail)):
                clean_line = _clean_for_stream(line)
                if previous == clean_line and not re.search(
                    r"\b(?:quote|repeat|verbatim|echo|recite)\b", self.request, re.I
                ):
                    continue
                if _tail_speakable(clean_line):
                    self.queue.put(clean_line)
                    previous = clean_line
        self.queue.put(None)
        if wait:
            self.thread.join()
        self.thread = None
        return True
