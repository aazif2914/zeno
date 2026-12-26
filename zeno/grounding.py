"""Grounded answering: cite sources or abstain; verify numbers before speaking.

This is the anti-hallucination layer. It is deliberately strict and pure
so it can be unit-tested without any model.
"""
from __future__ import annotations

import re

ABSTAIN = "I don't have a source for that yet."

_NUMBER_RE = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+\.\d+|\d+")


def sources_block(sources: list[dict]) -> str:
    """Render sources as a citable block: [S1] text (source: ...)"""
    lines = []
    for i, s in enumerate(sources, 1):
        text = str(s.get("text") or s.get("title") or "").strip()
        if not text:
            continue
        lines.append(f"[S{i}] {text} (source: {s.get('source') or s.get('url') or 'memory'})")
    return "\n".join(lines)


def numbers_in(text: str) -> set[str]:
    out = set()
    for m in _NUMBER_RE.findall(text or ""):
        out.add(m.replace(",", ""))
        out.add(m)
    return out


def verify(answer: str, sources_text: str) -> tuple[bool, list[str]]:
    """Check numeric claims in `answer` against `sources_text`.

    Returns (ok, problems). Pure arithmetic answers should pass their
    inputs in sources_text; anything else numeric and unsourced fails.
    """
    problems = []
    src_nums = numbers_in(sources_text)
    # Normalize: treat 1,299 == 1299
    src_norm = {n.replace(",", "") for n in src_nums}
    for n in numbers_in(answer):
        if n.replace(",", "") not in src_norm:
            problems.append(f"unverified number: {n}")
    return (not problems), problems


_ABSTAIN_PHRASES = (
    "don't have a source", "do not have a source", "no source for that",
    "not in the sources", "not in my sources", "isn't in the sources",
    "is not in the sources", "sources do not contain", "sources don't contain",
)


def _strip_citations(text: str) -> str:
    """Remove inline [S#] markers cleanly without leaving dangling punctuation."""
    out = re.sub(r"[ \t]*\[\s*S#?\d+(?:\s*,\s*S#?\d+)*\s*\]", "", text)
    out = re.sub(r"\s+\b(?:and|or)\s*([.,!?])", r"\1", out)
    out = re.sub(r"[ \t]+([.,!?])", r"\1", out)
    return re.sub(r"[ \t]{2,}", " ", out).strip()


def compose_grounded_reply(raw_answer: str, sources: list[dict], *, audience: str = "owner", channel: str | None = None) -> str:
    """Post-process a model answer.

    Discipline: persona leaks and empty replies abstain. When Boss's own
    facts are concerned (sources present) the model is told to abstain if
    they don't cover the question, and that abstention is normalised here.
    Number verification only applies to cited (sourced-claim) answers.
    General-knowledge answers pass through: a companion must answer normal
    questions instead of refusing everything unsourced.
    """
    text = (raw_answer or "").strip()
    if not sources:
        text = _strip_citations(text)
    if not text:
        return ABSTAIN
    from .persona import fix_persona_leak, humanize_reply, is_persona_leak  # local import: avoid cycle

    if is_persona_leak(text):
        # Reference behaviour (OpenUltron _persona): rewrite the model's
        # self-description into Zeno's identity and keep the answer,
        # rather than discarding the whole reply as an abstention.
        text = fix_persona_leak(text).strip()
        if not text or is_persona_leak(text):
            return ABSTAIN
    if channel is None:
        try:
            from .speech_stream import current_speech

            channel = "voice" if current_speech.get() else "text"
        except Exception:
            channel = "text"
    text = humanize_reply(text, audience=audience, channel=channel)
    if sources:
        lower = text.lower()
        if any(p in lower for p in _ABSTAIN_PHRASES):
            return ABSTAIN
        if "[S" in text:  # cited answer: verify numbers first, then clean inline tags for human speech
            ok, _ = verify(text, sources_block(sources) + "\n" + "\n".join(
                str(s.get("text") or "") for s in sources))
            text = _strip_citations(text)
            if not ok and _NUMBER_RE.search(text):
                return text + "\n\nSome numbers above aren't in my sources. Verify them before relying on them."
        return text
    return text
