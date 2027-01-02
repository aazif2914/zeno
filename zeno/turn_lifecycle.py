"""Track turns per running Brain and cancel only during model generation."""
from __future__ import annotations

from collections import deque
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from threading import Event, RLock
import time
import uuid

TERMINAL = frozenset({"completed", "failed", "cancelled", "waiting_approval", "partial", "denied", "blocked", "submitted", "preview"})
current_turn = ContextVar("lifecycle_turn", default=None)
_wall_time = time.time
_lock = RLock()
_active = {}
_recent = deque(maxlen=24)


class TurnCancelled(Exception):
    """The user cancelled before a proposed action could run."""


@dataclass(slots=True)
class Turn:
    brain: object
    thread: int
    channel: str
    request_id: str = ""
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    phase: str = "queued"
    cancellable: bool = False
    updated_at: float = field(default_factory=_wall_time)
    cancelled: Event = field(default_factory=Event)
    tools: list = field(default_factory=list)

    def change(self, phase: str, *, cancellable: bool | None = None) -> None:
        with _lock:
            if self.phase in TERMINAL:
                return
            self.phase, self.updated_at = phase, _wall_time()
            if cancellable is not None:
                self.cancellable = cancellable
            if phase in TERMINAL:
                self.cancellable = False
                if phase == "cancelled":
                    self.cancelled.set()
                _active.pop(self.id, None)
                _recent.appendleft(self)

    def public(self) -> dict:
        return {"id": self.id, "phase": self.phase, "channel": self.channel, "thread": self.thread,
                "cancellable": self.cancellable, "updated_at": self.updated_at, "request_id": self.request_id}


def begin(brain, thread: int, channel: str, *, request_id: str = "") -> Turn:
    turn = Turn(brain, thread, channel, request_id=request_id)
    with _lock:
        _active[turn.id] = turn
    return turn


def snapshot(brain) -> list[dict]:
    with _lock:
        rows = [*reversed(_active.values()), *_recent]
        return [turn.public() for turn in rows if turn.brain is brain][:12]


def has_active_turns() -> bool:
    with _lock:
        return bool(_active)


def desktop_phase() -> str:
    with _lock:
        if _active:
            return next(reversed(_active.values())).phase
        if _recent and _recent[0].phase == "failed" and _wall_time() - _recent[0].updated_at < 8:
            return "failed"
        return "idle"


def cancel(brain, turn_id: str) -> bool:
    with _lock:
        turn = _active.get(turn_id)
        if turn is None or turn.brain is not brain or not turn.cancellable:
            return False
        turn.change("cancelled")
        return True


def phase(value: str) -> None:
    if turn := current_turn.get():
        turn.change(value)


def checkpoint() -> None:
    turn = current_turn.get()
    if turn is not None and turn.cancelled.is_set():
        raise TurnCancelled


def record_tool(memory, name, execute, *args):
    from .actions import ActionResult
    import sqlite3

    started = time.perf_counter()
    result = None
    try:
        result = execute(*args)
        return result
    finally:
        outcome = result.status if isinstance(result, ActionResult) else ("failed" if result is None else "returned")
        turn = current_turn.get()
        if turn and len(turn.tools) < 12:
            from .chat_tools import CHAT_TOOLS
            known = any(tool["name"] == name for tool in CHAT_TOOLS)
            turn.tools.append({"name": name if known else "other", "status": outcome,
                               "ms": round((time.perf_counter() - started) * 1000)})
        try:
            memory.record_route_experience("tool-" + name, outcome or "returned",
                                           round((time.perf_counter() - started) * 1000))
        except sqlite3.Error:
            pass


@contextmanager
def model_wait():
    turn = current_turn.get()
    checkpoint()
    if turn:
        turn.change("thinking", cancellable=True)
    try:
        yield
    finally:
        if turn:
            with _lock:
                checkpoint()
                turn.cancellable = False

