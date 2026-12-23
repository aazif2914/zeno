"""Groups: multi-member conversations for Zeno.

A group has human members (paired devices / named people) and agent members
(registry ids from agents.py), one shared message log, and an optional bound
Memory thread. Storage mirrors the device registry: one JSON file, atomic
writes, strict validation on load. Generation/deliberation over groups lives
in the council/orchestrator layer; this module owns membership, history,
and the speak-policy rules.
"""
from __future__ import annotations

import json
import secrets
import threading
import time
from pathlib import Path
from tempfile import NamedTemporaryFile

from .agents import AGENT_BY_ID

MEMBER_KINDS = ("human", "agent")
SENDER_KINDS = ("human", "agent", "system")
MAX_GROUPS = 64
MAX_MEMBERS = 32
MAX_MESSAGES_KEPT = 500
MAX_TEXT = 4000


def _safe_int(value, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _safe_float(value, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _clean_ref(ref_id: str) -> str:
    ref = str(ref_id or "").strip()
    if not (1 <= len(ref) <= 64) or any(ord(c) < 32 for c in ref):
        raise ValueError("member reference must be 1-64 printable characters")
    return ref


class GroupStore:
    def __init__(self, path: Path | None = None):
        self.path = path
        self.lock = threading.RLock()
        self.groups = self._load()

    def _load(self) -> dict:
        if self.path is None:
            return {}
        try:
            with self.path.open(encoding="utf-8") as fh:
                raw = json.loads(fh.read(2_000_000))
        except (OSError, ValueError):
            return {}
        if not isinstance(raw, dict):
            return {}
        groups = {}
        for gid, rec in list(raw.items())[:MAX_GROUPS]:
            if not (isinstance(rec, dict) and isinstance(rec.get("name"), str)
                    and isinstance(rec.get("members"), list)
                    and isinstance(rec.get("messages"), list)):
                continue
            members = []
            for m in rec["members"][:MAX_MEMBERS]:
                if isinstance(m, dict) and m.get("kind") in MEMBER_KINDS \
                        and isinstance(m.get("ref_id"), str) and m["ref_id"]:
                    members.append({"kind": m["kind"], "ref_id": m["ref_id"][:64],
                                    "role": str(m.get("role") or "member")[:32],
                                    "joined_at": _safe_float(m.get("joined_at")),
                                    "model": str(m.get("model") or "")[:80],
                                    "thread_id": max(0, _safe_int(m.get("thread_id")))})
            messages = []
            for msg in rec["messages"][-MAX_MESSAGES_KEPT:]:
                if isinstance(msg, dict) and msg.get("sender_kind") in SENDER_KINDS \
                        and isinstance(msg.get("text"), str):
                    messages.append({"seq": _safe_int(msg.get("seq")),
                                     "sender_kind": msg["sender_kind"],
                                     "sender_id": str(msg.get("sender_id") or "")[:64],
                                     "text": msg["text"][:MAX_TEXT],
                                     "ts": _safe_float(msg.get("ts"))})
            thread_id = max(0, _safe_int(rec.get("thread_id")))
            groups[str(gid)] = {"id": str(gid), "name": rec["name"][:80],
                                "thread_id": thread_id,
                                "created_at": _safe_float(rec.get("created_at")),
                                "members": members, "messages": messages}
        return groups

    def _save(self) -> None:
        if self.path is None:
            return
        folder = self.path.parent
        folder.mkdir(parents=True, exist_ok=True)
        tmp = NamedTemporaryFile("w", encoding="utf-8", dir=folder, delete=False)
        staged = Path(tmp.name)
        try:
            with tmp:
                json.dump(self.groups, tmp)
            staged.replace(self.path)
        finally:
            staged.unlink(missing_ok=True)

    def _record(self, group_id: str) -> dict:
        rec = self.groups.get(str(group_id or ""))
        if rec is None:
            raise KeyError(group_id)
        return rec

    @staticmethod
    def _public(rec: dict, include_messages: bool = False) -> dict:
        out = {"id": rec["id"], "name": rec["name"], "thread_id": rec["thread_id"],
               "created_at": rec["created_at"],
               "members": [dict(m) for m in rec["members"]],
               "message_count": len(rec["messages"])}
        if include_messages:
            out["messages"] = [dict(m) for m in rec["messages"]]
        return out

    def create(self, name: str) -> dict:
        clean = " ".join(str(name or "").split())[:80]
        if not clean:
            raise ValueError("group name is required")
        with self.lock:
            if len(self.groups) >= MAX_GROUPS:
                raise ValueError("Zeno already has the maximum number of groups.")
            gid = secrets.token_hex(8)
            self.groups[gid] = {"id": gid, "name": clean, "thread_id": 0,
                                "created_at": time.time(), "members": [],
                                "messages": []}
            self._save()
            return self._public(self.groups[gid])

    def get(self, group_id: str, *, include_messages: bool = False) -> dict:
        with self.lock:
            return self._public(self._record(group_id), include_messages)

    def list_groups(self, *, include_messages: bool = False) -> list[dict]:
        with self.lock:
            return [self._public(r, include_messages)
                    for r in sorted(self.groups.values(), key=lambda r: r["created_at"])]

    def delete(self, group_id: str) -> bool:
        with self.lock:
            if self.groups.pop(str(group_id or ""), None) is None:
                return False
            self._save()
            return True

    def add_member(self, group_id: str, kind: str, ref_id: str, role: str = "member",
                   model: str = "", thread_id: int = 0) -> dict:
        if kind not in MEMBER_KINDS:
            raise ValueError(f"member kind must be one of {MEMBER_KINDS}")
        ref = _clean_ref(ref_id)
        if kind == "agent" and ref not in AGENT_BY_ID:
            raise ValueError(f"unknown agent: {ref}")
        with self.lock:
            rec = self._record(group_id)
            for m in rec["members"]:
                if m["kind"] == kind and m["ref_id"] == ref:
                    return dict(m)  # idempotent
            if len(rec["members"]) >= MAX_MEMBERS:
                raise ValueError("group already has the maximum number of members")
            if isinstance(thread_id, bool):
                raise ValueError("thread_id must be a non-negative int")
            member = {"kind": kind, "ref_id": ref,
                      "role": str(role or "member").strip()[:32] or "member",
                      "joined_at": time.time(),
                      "model": str(model or "").strip()[:80],
                      "thread_id": max(0, _safe_int(thread_id))}
            rec["members"].append(member)
            self._save()
            return dict(member)

    def remove_member(self, group_id: str, kind: str, ref_id: str) -> bool:
        with self.lock:
            rec = self._record(group_id)
            kept = [m for m in rec["members"]
                    if not (m["kind"] == kind and m["ref_id"] == str(ref_id or "").strip())]
            if len(kept) == len(rec["members"]):
                return False
            rec["members"] = kept
            self._save()
            return True

    def members(self, group_id: str) -> list[dict]:
        with self.lock:
            return [dict(m) for m in self._record(group_id)["members"]]

    def set_thread(self, group_id: str, thread_id: int) -> dict:
        if isinstance(thread_id, bool) or not isinstance(thread_id, int) or thread_id < 0:
            raise ValueError("thread_id must be a non-negative int")
        with self.lock:
            rec = self._record(group_id)
            rec["thread_id"] = thread_id
            self._save()
            return self._public(rec)

    def post_message(self, group_id: str, sender_kind: str, sender_id: str, text: str) -> dict:
        if sender_kind not in SENDER_KINDS:
            raise ValueError(f"sender_kind must be one of {SENDER_KINDS}")
        clean = str(text or "").strip()
        if not (1 <= len(clean) <= MAX_TEXT):
            raise ValueError(f"message must be 1-{MAX_TEXT} characters")
        with self.lock:
            rec = self._record(group_id)
            seq = (rec["messages"][-1]["seq"] + 1) if rec["messages"] else 1
            msg = {"seq": seq, "sender_kind": sender_kind,
                   "sender_id": str(sender_id or "")[:64], "text": clean,
                   "ts": time.time()}
            rec["messages"].append(msg)
            rec["messages"] = rec["messages"][-MAX_MESSAGES_KEPT:]
            self._save()
            return dict(msg)

    def history(self, group_id: str, limit: int = 20) -> list[dict]:
        with self.lock:
            msgs = self._record(group_id)["messages"]
            return [dict(m) for m in msgs[-max(1, int(limit)):]]

    def __len__(self) -> int:
        with self.lock:
            return len(self.groups)


def decide_speak(*, mentioned: bool = False, direct_question: bool = False,
                 turns_since_agent: int = 0, last_was_agent: bool = False,
                 has_value_hint: bool = False) -> tuple[bool, str]:
    """Group-chat speak policy as deterministic rules.

    Mirrors the reference group-chat etiquette: respond when mentioned or
    asked directly; never pile onto your own last message; otherwise speak
    only when the conversation has moved on and you can add value.
    Returns (should_respond, reason_code).
    """
    if last_was_agent and not mentioned and not direct_question:
        return False, "avoid_triple_tap"
    if mentioned:
        return True, "mentioned"
    if direct_question:
        return True, "direct_question"
    if turns_since_agent >= 2 and has_value_hint:
        return True, "adds_value"
    return False, "stay_silent"
