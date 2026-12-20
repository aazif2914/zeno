"""Interactive voice/text Viva, Pitch, and Parent-Q&A Simulator."""
from __future__ import annotations

from dataclasses import dataclass, field

from .grounding import sources_block
from .providers.base import ProviderError
from .providers.router import call_brain

SIM_KINDS = {
    "exam": "strict examiner testing concept mastery step by step",
    "pitch": "candid investor/client asking tough business and margin objections",
    "parent": "thoughtful parent asking practical school-policy questions",
}


@dataclass
class SimSession:
    kind: str
    topic: str
    round_num: int = 1
    max_rounds: int = 5
    history: list[tuple[str, str]] = field(default_factory=list)
    last_question: str = ""


class Simulator:
    """In-memory turn-by-turn practice session (safe to attach to Brain)."""

    def __init__(self):
        self.session: SimSession | None = None

    @property
    def active(self) -> bool:
        return self.session is not None

    def stop(self) -> str:
        if not self.session:
            return "No simulation is running."
        s = self.session
        self.session = None
        return f"Ended {s.kind} simulator ({len(s.history)} answer(s) completed) on {s.topic}."

    def status(self) -> str:
        if not self.session:
            return "Simulator idle. Start with `sim start exam|pitch|parent <topic>`."
        s = self.session
        return f"Active {s.kind} simulator on '{s.topic}' — round {s.round_num}/{s.max_rounds}."

    def start(self, kind: str, topic: str, *, second_brain=None, answer_fn=None) -> str:
        k = (kind or "exam").strip().lower()
        if k not in SIM_KINDS:
            k = "exam"
        clean_topic = (topic or "").strip() or ("general syllabus" if k == "exam" else "your pitch")
        self.session = SimSession(kind=k, topic=clean_topic)
        src_text = ""
        if second_brain is not None:
            try:
                hits = second_brain.recall(clean_topic, limit=3)
                src_text = sources_block(
                    [{"text": f"{h['title']}: {h['content'][:450]}", "source": f"second-brain:{h['domain']}#{h['id']}"}
                     for h in hits]
                )
            except Exception:
                src_text = ""
        prompt = (
            f"Role: {SIM_KINDS[k]}.\n"
            f"Topic: {clean_topic}.\n"
            + (f"Saved notes:\n{src_text}\n" if src_text else "")
            + "Ask ONE sharp opening question only (no preamble, no answer)."
        )
        fn = answer_fn or call_brain
        try:
            res = fn(prompt, system="You are Zeno running a live practice simulation.", purpose="chat")
            question = str((res or {}).get("content") or "").strip()
        except (ProviderError, Exception):
            question = f"Let's begin on {clean_topic}: explain the single most important principle or value proposition in two sentences."
        self.session.last_question = question
        return f"[{k.title()} Simulator · Q1/{self.session.max_rounds}] {question}\n(Reply naturally, or say `sim stop` anytime.)"

    def answer(self, user_text: str, *, suite=None, answer_fn=None) -> str:
        s = self.session
        if s is None:
            return "No simulation is running."
        ans = (user_text or "").strip()
        s.history.append((s.last_question, ans))
        finished = s.round_num >= s.max_rounds
        fn = answer_fn or call_brain
        prompt = (
            f"Role: {SIM_KINDS[s.kind]}.\nTopic: {s.topic}.\n"
            f"Question asked: {s.last_question}\nUser answered: {ans}\n\n"
            "Give brief honest feedback (1-2 sentences, include Score X/10). "
            + ("Summarize 1 key strength and 1 thing to improve next." if finished
               else "Then ask the next single focused follow-up question.")
        )
        try:
            res = fn(prompt, system="You are Zeno grading a live practice simulation honestly.", purpose="chat")
            reply = str((res or {}).get("content") or "").strip()
        except (ProviderError, Exception):
            reply = "Answer recorded. " + ("Session complete — review your notes." if finished else "Next: give a concrete example to back that up.")
        if s.kind == "exam" and suite is not None and any(tag in reply.lower() for tag in ("0/10", "1/10", "2/10", "3/10", "4/10", "5/10", "incorrect", "wrong", "missed")):
            try:
                suite.card_add(s.topic[:60], s.last_question[:300], ans[:300] or "Review this concept")
            except Exception:
                pass
        if finished:
            self.session = None
            return f"[Simulation Complete]\n{reply}"
        s.round_num += 1
        s.last_question = reply
        return f"[{s.kind.title()} Simulator · Q{s.round_num}/{s.max_rounds}]\n{reply}"
