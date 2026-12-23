"""Group chat runtime: post a message, let agent members answer by policy.

Deterministic single-responder step (first agent member, or the mentioned
one). Multi-agent deliberation is council territory (see council.py
run_group_council); this runtime keeps everyday group chat lively without
every agent piling onto every message.
"""
from __future__ import annotations

import threading

from .agents import AGENT_BY_ID
from .groups import decide_speak

_QUESTION_WORDS = ("what", "why", "how", "when", "where", "who", "should",
                   "can", "is", "are", "do", "does", "any")


def _direct_question(text: str) -> bool:
    t = text.strip().lower()
    return t.endswith("?") or t.split(" ", 1)[0] in _QUESTION_WORDS


def _mentioned_agent(text: str, agent_ids: list[str]):
    low = text.lower()
    for agent_id in agent_ids:
        agent = AGENT_BY_ID.get(agent_id)
        if f"@{agent_id}" in low or (agent and f"@{agent.name.lower()}" in low):
            return agent_id
    return None


class GroupRuntime:
    def __init__(self, store, *, second_brain=None, answer_fn=None):
        self.store = store
        self.second_brain = second_brain
        self.answer_fn = answer_fn
        self._lock = threading.Lock()

    def _ask(self, prompt: str, system: str, model: str = "") -> str:
        fn = self.answer_fn
        if fn is None:
            from .providers.router import call_brain
            fn = call_brain
        if model:
            try:
                res = fn(prompt, system=system, purpose="chat", model=model)
            except TypeError:
                res = fn(prompt, system=system, purpose="chat")
        else:
            res = fn(prompt, system=system, purpose="chat")
        return str((res or {}).get("content") or "").strip()

    def post_and_reply(self, group_id: str, sender_kind: str, sender_id: str,
                       text: str) -> dict:
        # Serialize decide+answer so concurrent posts cannot both trigger
        # replies to the same moment (agent replies are synchronous anyway).
        with self._lock:
            return self._post_and_reply(group_id, sender_kind, sender_id, text)

    def _post_and_reply(self, group_id: str, sender_kind: str, sender_id: str,
                        text: str) -> dict:
        """Post a message, then let policy pick at most one agent to answer."""
        msg = self.store.post_message(group_id, sender_kind, sender_id, text)
        members = self.store.members(group_id)
        agent_ids = [m["ref_id"] for m in members if m["kind"] == "agent"]
        if not agent_ids:
            return {"posted": msg, "replies": [], "spoke": False,
                    "reason": "no_agent_members"}

        history = self.store.history(group_id, limit=30)
        turns_since_agent = 0
        last_was_agent = False
        for past in reversed(history[:-1]):
            if past["sender_kind"] == "agent":
                last_was_agent = True
                break
            turns_since_agent += 1

        mentioned = _mentioned_agent(text, agent_ids)
        direct_q = _direct_question(text)
        should, reason = decide_speak(
            mentioned=bool(mentioned), direct_question=direct_q,
            turns_since_agent=turns_since_agent, last_was_agent=last_was_agent,
            has_value_hint=direct_q or len(text) >= 40)
        if not should:
            return {"posted": msg, "replies": [], "spoke": False, "reason": reason}

        agent_id = mentioned or agent_ids[0]
        member_model = next((str(m.get("model") or "") for m in members
                             if m["kind"] == "agent" and m["ref_id"] == agent_id), "")
        agent = AGENT_BY_ID.get(agent_id)
        name = agent.name if agent else agent_id
        mission = agent.mission if agent else ""
        lines = "\n".join(f"{m['sender_id'] or m['sender_kind']}: {m['text']}"
                          for m in history[-10:])
        prompt = (f"GROUP CONVERSATION:\n{lines}\n\n"
                  f"You are {name}. {mission} "
                  "Reply to the latest message in 1-3 sentences, as that agent.")
        system = (f"You are Zeno's {name} speaking in a group chat. Be practical "
                  "and concise; do not claim to be human members of the group.")
        try:
            reply = self._ask(prompt, system, member_model)
        except Exception:
            reply = ""
        replies = []
        if reply:
            replies.append(self.store.post_message(
                group_id, "agent", agent_id, reply[:4000]))
        return {"posted": msg, "replies": replies, "spoke": bool(replies),
                "reason": reason, "agent_id": agent_id}
