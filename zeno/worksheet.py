"""Worksheet generator: fill-in-the-blank exercises from any passage.

Deterministic (no model needed): mask evenly-spaced long words from the
passage and return the exercise plus an answer key. Teachers paste a
paragraph; students get a printable blanked version.
"""
from __future__ import annotations

import re

_WORD = re.compile(r"[A-Za-z][A-Za-z'\-]{5,}")


def make_fill_blank(passage: str, num: int = 5) -> dict:
    text = " ".join(str(passage or "").split())
    if len(text) < 40:
        return {"ok": False,
                "detail": "Give a longer passage (at least a sentence or two) to blank out."}
    try:
        count = max(1, min(20, int(num)))
    except (TypeError, ValueError):
        count = 5
    matches = list(_WORD.finditer(text))
    candidates = [m for m in matches if len(m.group(0)) >= 6]
    if len(candidates) < count:
        count = max(1, len(candidates))
    if not candidates:
        return {"ok": False, "detail": "No long words found to blank out in that passage."}
    # Evenly spaced picks across the candidate list (deterministic).
    picks = []
    step = len(candidates) / count
    for i in range(count):
        picks.append(candidates[int(i * step)])
    answers = [m.group(0) for m in picks]
    out = []
    last = 0
    for idx, m in enumerate(picks, 1):
        out.append(text[last:m.start()])
        out.append(f"({idx}) ____")
        last = m.end()
    out.append(text[last:])
    exercise = "".join(out)
    key = "\n".join(f"{i}. {a}" for i, a in enumerate(answers, 1))
    return {"ok": True, "exercise": exercise, "answers": answers,
            "text": f"Exercise:\n{exercise}\n\nAnswer key:\n{key}"}
