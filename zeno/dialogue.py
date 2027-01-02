"""Small conversational policies shared by voice and text. No model calls."""

import re

from .actions import ActionResult

_VERBATIM = re.compile(
    r"\b(?:quote|repeat|verbatim|translate|rewrite|echo|spell|transcribe|proofread|say exactly)\b", re.I
)
_REPLAY = re.compile(
    r"(?:please )?(?:say that again|repeat (?:that|your (?:last )?(?:reply|answer))|what did you (?:just )?say)(?: please)?[?.!]*",
    re.I,
)


def is_replay(text):
    return bool(_REPLAY.fullmatch(text.strip()))


def replay(memory, thread, text):
    """A spoken repeat is a read. Never feed a previous command back to dispatch."""
    if not is_replay(text):
        return None
    rows = memory.recent_turns(limit=1, thread_id=thread)
    if not rows:
        return ActionResult("I don't have an earlier answer in this conversation yet.", "clarify")
    return ActionResult(rows[-1]["reply"], "done")


def echo_boundary(request, answer):
    """Keep requested quotations and intact answers that happen to start similarly."""
    request = request.strip().rstrip(" .!?")
    if len(request.split()) < 3 or _VERBATIM.search(request):
        return None
    pattern = r"\s+".join(re.escape(word) for word in request.split())
    match = re.match(r"^\s*(?:user:\s*)?" + pattern + r"(?:[.!?:]+\s+|\s*\n+)", answer, re.I)
    return match


_OPENING = re.compile(
    r"^\s*(?:sure|of course|absolutely|certainly|happy to help|great question)"
    r"(?:,? (?:boss|sir))?[.!]+(?:\s+|$)", re.I
)


def without_opening(request, answer, *, streaming=False):
    """Hold a routine opening until we know whether it is the whole answer."""
    if _VERBATIM.search(request):
        return answer
    rest = answer
    while match := _OPENING.match(rest):
        rest = rest[match.end():]
    return rest if rest.strip() or streaming else answer


def drop_echo(request, answer):
    answer = without_opening(request, answer)
    match = echo_boundary(request, answer)
    if match and answer[match.end() :].strip():
        return without_opening(request, answer[match.end() :].strip())
    return answer


def is_repair(text, recent):
    if not recent:
        return False
    return bool(
        re.match(
            r"^(?:actually|instead|no|i meant|i mean|try again|that['\u2019]s wrong|you repeated|stop repeating)\b",
            text,
            re.I,
        )
    )


def guidance(text, recent):
    """Current intent and outcome outrank stale conversational wording."""
    cues = [
        "Lead with the result. Do not echo the request, recap the last answer or add a routine closing offer. "
        "Use a calm, conversational tone. Preserve names, dates and constraints the user already supplied."
    ]
    if recent:
        previous = recent[-1]
        if previous.get("status") in ("failed", "partial", "waiting_approval", "running"):
            cues.append(
                "The previous task is unresolved. Its status is "
                + previous["status"]
                + ". Do not imply it finished or silently repeat an action."
            )
        if previous["text"].strip().casefold() == text.strip().casefold():
            cues.append(
                "The user asked again. Address what may have been missed using a different explanation. "
                "Only describe a change when supported by new evidence."
            )
        if re.match(r"^(?:actually|instead|no[ ,]|i meant|make it|change that|only )", text, re.I):
            cues.append(
                "Apply the correction to the active request. Keep all unrelated constraints. "
                "The correction is not authorization to send or publish."
            )
    return " ".join(cues)
