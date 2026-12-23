"""Thread-backed chat handler for Zeno Connect.

One persistent conversation thread per paired device, stored in the active
workspace Memory (so profile isolation applies). Recent turns are passed as
system context; the thread's pinned model (if any) is honored. Replies are
saved through Memory.save_turn, which redacts secrets on the way in.
"""
from __future__ import annotations

_HISTORY_LIMIT = 8
_SYSTEM_CAP = 6000


def make_thread_chat(memory, registry, command_router=None):
    def handler(device, text: str) -> str:
        from ..providers.base import reply_budget
        from ..providers.router import call_brain
        from .phone_commands import parse_phone_command

        thread_id = int(device.get("thread_id") or 0)
        if not thread_id or memory.get_thread(thread_id) is None:
            thread_id = int(memory.create_thread()["id"])
            registry.set_thread_id(device["id"], thread_id)

        if command_router is not None and device.get("tier") == "control":
            parsed = parse_phone_command(text)
            if parsed:
                action, params = parsed
                try:
                    reply = str(command_router(device, action, params) or "").strip()
                except Exception:
                    reply = "Phone command could not be queued. Try again from the PC."
                if reply:
                    try:
                        memory.save_turn(text, reply, "connect", thread_id=thread_id)
                    except Exception:
                        pass  # persistence is best-effort; the reply still counts
                return reply

        history = memory.thread_turns(thread_id, limit=_HISTORY_LIMIT)
        system = None
        if history:
            joined = "\n".join(f"User: {t['text']}\nZeno: {t['reply']}" for t in history)
            system = ("Conversation so far on this phone:\n" + joined +
                      "\nContinue naturally as Zeno.")
            if len(system) > _SYSTEM_CAP:
                system = system[-_SYSTEM_CAP:]

        model = memory.get_thread_model(thread_id) or None
        with reply_budget(32):
            result = call_brain(text, purpose="chat", text_only=True,
                                system=system, model=model)
        reply = str(result.get("content") or "").strip()
        if reply:
            try:
                memory.save_turn(text, reply, "connect", thread_id=thread_id)
            except Exception:
                pass  # persistence is best-effort; the reply still counts
        return reply

    return handler
