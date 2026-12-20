"""Declarative command registry for Brain._handle_inner()."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable

from .actions import ActionResult


@dataclass(frozen=True)
class CommandSpec:
    name: str
    matcher: Callable[[str, str], object]
    handler: Callable[[object, str, str, object], str | None]
    agent: str = ""
    help_text: str = ""


class CommandRegistry:
    def __init__(self):
        self._commands: list[CommandSpec] = []

    def register(
        self,
        name: str,
        matcher: Callable[[str, str], object],
        *,
        agent: str = "",
        help_text: str = "",
    ):
        def decorator(fn: Callable[[object, str, str, object], str | None]):
            self._commands.append(
                CommandSpec(name=name, matcher=matcher, handler=fn, agent=agent, help_text=help_text)
            )
            return fn

        return decorator

    def dispatch(self, brain, text: str, low: str) -> str | None:
        for spec in self._commands:
            matched = spec.matcher(text, low)
            if matched:
                out = spec.handler(brain, text, low, matched)
                if out is not None:
                    return out
        return None

    def list_commands(self) -> list[dict]:
        return [{"name": c.name, "agent": c.agent, "help": c.help_text} for c in self._commands]


COMMAND_REGISTRY = CommandRegistry()


@COMMAND_REGISTRY.register(
    "workflow_natural_plan",
    lambda t, low: re.match(r"^(?:please\s+)?plan\s+(?:a\s+)?(?:business\s+)?workflow\s+(?:for|to)\s+(.+)$", t, re.I),
    agent="architect",
    help_text="plan a workflow for <goal>",
)
def _handle_workflow_plan(brain, text: str, low: str, match) -> str:
    from .orchestrator import run_objective

    return run_objective(brain, match.group(1).strip(" .!?"), execute=False)


@COMMAND_REGISTRY.register(
    "workflow_natural_run",
    lambda t, low: re.match(r"^(?:please\s+)?(?:run|start|create|build|automate)\s+(?:a\s+)?(?:business\s+)?workflow\s+(?:for|to)\s+(.+)$", t, re.I),
    agent="operator",
    help_text="run a workflow for <goal>",
)
def _handle_workflow_run(brain, text: str, low: str, match) -> str:
    from .orchestrator import start_objective

    oid = start_objective(brain, match.group(1).strip(" .!?"))
    return f"Workflow #{oid} is queued. Track it with `objective status {oid}` or in Workflows."


@COMMAND_REGISTRY.register(
    "document_ingest",
    lambda t, low: re.match(r"^(?:learn\s+file|read\s+pdf|ingest\s+(?:pdf|doc|file))\s+(.+)$", t, re.I),
    agent="memory",
    help_text="learn file <path> / read pdf <path>",
)
def _handle_document_ingest(brain, text: str, low: str, match) -> str:
    from .office import ingest_document

    res = ingest_document(brain.memory, match.group(1).strip())
    if not res.get("ok"):
        return ActionResult(f"Boss, {res.get('detail', 'could not read that file.')}", "failed")
    return ActionResult(f"{res['detail']}\nPreview: {res.get('preview', '')}", "done")


@COMMAND_REGISTRY.register(
    "youtube_explain",
    lambda t, low: (
        re.search(r"https?://[^\s'\"]+", t)
        if any(w in low for w in ("explain", "summarize", "summarise", "what is this", "what's this",
                                  "tell me about", "watch and explain", "breakdown", "break down"))
        and "watch and learn" not in low and "build" not in low and "website" not in low
        else None
    ),
    agent="researcher",
    help_text="explain <youtube-or-shorts-url>",
)
def _handle_youtube_explain(brain, text: str, low: str, match) -> str | None:
    from .learning import youtube_video_id
    from .video_build import explain_video

    url = match.group(0).strip(".,)")
    if not youtube_video_id(url):
        return None
    return explain_video(brain.memory, url, text)


@COMMAND_REGISTRY.register(
    "spoken_desktop_request",
    lambda t, low: re.fullmatch(
        r"(?:(?:can|could|would|will) you\s+)?(?:please\s+)?"
        r"(?:((?:open|launch|start|bring up|pull up|fire up))\s+(?:(?:up|my|the|app)\s+)?"
        r"([a-z0-9 ._+-]{2,50}?)|(?:show|list|show me|what are)\s+(?:all\s+)?(?:my\s+)?"
        r"(?:open|running)\s+(?:apps|windows|programs))"
        r"(?: for me)?(?:,? please)?[.!?]*", low),
    agent="operator", help_text="Could you open Calculator for me?",
)
def _spoken_desktop(brain, text, low, match):
    from .chat_tools import execute_tool_call

    if not match[1]:
        return execute_tool_call(brain, "list_windows", {})
    target = match[2].strip()
    target = {"vs code": "vscode", "visual studio code": "vscode",
              "file explorer": "explorer", "google chrome": "chrome"}.get(target, target)
    # Keep the original Chrome profile handler for explicit Chrome commands.
    if target == "chrome" and re.fullmatch(r"(?:open|launch|start) chrome", low):
        return None
    return _launch_known(brain, target)


@COMMAND_REGISTRY.register(
    "chrome_profile_open",
    lambda t, low: re.match(r"^(?:open|launch|start)\s+chrome(?:\s+(?:with\s+)?(.+))?$", t, re.I),
    agent="operator",
    help_text="open chrome <profile>",
)
def _handle_chrome_open(brain, text: str, low: str, match) -> str:
    from .workstation import open_chrome_profile

    res = open_chrome_profile((match.group(1) or "").strip())
    return ActionResult(res["detail"], "done" if res["ok"] else "failed")


@COMMAND_REGISTRY.register(
    "known_app_open",
    lambda t, low: re.match(r"^(?:open|launch|start)\s+([a-z0-9 ._+-]{2,40})$", low),
    agent="operator",
    help_text="open <app>",
)
def _handle_known_app(brain, text: str, low: str, match) -> str | None:
    return _launch_known(brain, match[1].strip())


def _launch_known(brain, candidate):
    from .workstation import APP_ALIASES, open_app

    resolved = brain.memory.resolve_app_alias(candidate)
    if candidate not in APP_ALIASES and resolved == candidate:
        return None
    res = open_app(resolved)
    return ActionResult(f"Right away — {res['detail']}." if res["ok"] else res["detail"],
                        "done" if res["ok"] else "failed")


_POLITE = r"(?:(?:can|could|would|will) you\s+)?(?:please\s+)?"
_DURATION = r"(\d{1,5}\s*(?:seconds?|secs?|s|minutes?|mins?|m|hours?|hrs?|h))"


@COMMAND_REGISTRY.register(
    "spoken_reminder",
    lambda t, low: re.fullmatch(_POLITE + r"remind me (?:in " + _DURATION
                                + r" to (.+?)|to (.+?) in " + _DURATION + r")[.?!]*", t, re.I),
    agent="operator", help_text="Remind me to stretch in 10 minutes",
)
def _spoken_reminder(brain, text, low, match):
    from .workstation import add_reminder, parse_duration

    duration = match[1] or match[4]
    seconds = parse_duration(duration)
    if not seconds:
        return ActionResult("How long should I wait before reminding you?", "clarify")
    item = add_reminder((match[2] or match[3]).strip(), seconds)
    return ActionResult(f"Reminder set. I’ll nudge you in {duration} to {item['text']}.", "done")


@COMMAND_REGISTRY.register(
    "spoken_scroll",
    lambda t, low: re.fullmatch(_POLITE + r"scroll (up|down)(?: (?:a little|please|for me))?[.?!]*", low),
    agent="operator", help_text="Could you scroll down?",
)
def _spoken_scroll(brain, text, low, match):
    from .chat_tools import execute_tool_call

    return execute_tool_call(brain, "desktop_control", {"do": "scroll", "amount": 5 if match[1] == "up" else -5})
