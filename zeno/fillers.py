"""Lightweight, zero-dependency spoken acknowledgements for slow tool calls.

Split-name matching separates ``mcp__<server>__<tool>`` (and pretty
``server · tool`` labels) so short words never collide across halves, and each
pool avoids repeating the same phrase twice in a row.
"""
from __future__ import annotations

import random
import re
from threading import Lock
from typing import Callable, Sequence


def _make_picker(pool: Sequence[str]) -> Callable[[], str]:
    items = tuple(pool)
    last = -1
    lock = Lock()

    def _pick() -> str:
        nonlocal last
        if not items:
            return ""
        if len(items) == 1:
            return items[0]
        with lock:
            idx = last
            while idx == last:
                idx = random.randrange(len(items))
            last = idx
            return items[idx]

    return _pick


WORKING = (
    "Working on it.",
    "Checking now.",
    "Pulling that up.",
    "Cross-referencing.",
    "Running the query.",
    "Searching.",
)

ACKNOWLEDGE = (
    "Understood.",
    "On it.",
    "Got it.",
    "Done.",
)

working = _make_picker(WORKING)
acknowledge = _make_picker(ACKNOWLEDGE)

_RULES: tuple[tuple[re.Pattern[str] | None, re.Pattern[str] | None, Callable[[], str]], ...] = (
    (None, re.compile(r"video|footage|\bclip\b|\breel\b"), _make_picker(("Preparing the video.", "Processing the clip."))),
    (re.compile(r"image|flux|dalle|midjourney|render"), re.compile(r"image|photo|thumbnail|render|upscale"), _make_picker(("Rendering now.", "Generating the image."))),
    (re.compile(r"playwright|puppeteer|chrome|browser"), re.compile(r"\bbrowser\b|navigate|open_url"), _make_picker(("Opening the browser.", "Navigating now."))),
    (re.compile(r"android|\badb\b|device"), re.compile(r"\bdevice\b|\bphone\b|\bapk\b"), _make_picker(("Reaching the device.", "Connecting to your phone."))),
    (re.compile(r"gmail|\bmail\b"), re.compile(r"gmail|\bmail\b|email|inbox"), _make_picker(("Checking your mail.", "Reading the inbox."))),
    (None, re.compile(r"calendar|\bmeeting\b|\bschedule\b"), _make_picker(("Checking your calendar.", "Looking at your schedule."))),
    (re.compile(r"spotify|music|media"), re.compile(r"\bplay\b|\bmusic\b|playlist|\btrack\b"), _make_picker(("Queuing it up.", "Putting it on."))),
    (re.compile(r"^home|homeassistant|\bhass\b|\bhue\b"), re.compile(r"\blights?\b|thermostat|\bdimmer\b"), _make_picker(("Adjusting that now.", "Updating the device."))),
    (re.compile(r"github|linear|jira|sentry|git"), re.compile(r"\brepo\b|repository|\bissues?\b|pull_request|\bcommit\b"), _make_picker(("Checking the repository.", "Pulling the tracker."))),
    (re.compile(r"trade|market|quote|broker"), re.compile(r"premarket|tradebook|autotrader|\brisk\b|quote|position"), _make_picker(("Pulling the figures.", "Checking the market data."))),
    (re.compile(r"school|syllabus|parent|sub"), re.compile(r"syllabus|parent|substitute|attendance|circular"), _make_picker(("Checking school records.", "Pulling that schedule."))),
    (re.compile(r"exa|serper|serpapi|perplexity|tavily|brave|web"), re.compile(r"search|\bweb\b|\bfetch\b|crawl|research"), _make_picker(("Searching.", "Checking online."))),
)


def split_tool_name(tool_name: str) -> tuple[str, str]:
    """Return ``(server, tool)`` in lowercase for MCP or pretty names."""
    raw = str(tool_name or "").strip()
    m = re.match(r"^mcp__(.+?)__(.+)$", raw)
    if m:
        return m.group(1).lower(), m.group(2).lower()
    if " · " in raw:
        left, right = raw.split(" · ", 1)
        return left.strip().lower(), right.strip().lower()
    return "", raw.lower()


def for_tool(tool_name: str) -> str:
    """Pick a concise spoken progress cue suited to ``tool_name``."""
    server, tool = split_tool_name(tool_name)
    for srv_re, tool_re, picker in _RULES:
        if (srv_re is not None and server and srv_re.search(server)) or (
            tool_re is not None and tool and tool_re.search(tool)
        ):
            return picker()
    return working()
