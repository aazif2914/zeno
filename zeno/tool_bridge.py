"""Single, validated proposals for OpenCode text transports."""
import json
import re

from .private_text import mask_secrets

# Only lookups, calculators and actions reviewed in the existing approval inbox.
_INTENTS = {
    "desktop_control": r"click|type|press|hotkey|scroll|wait|open (?:the )?(?:url|link|https?)",
    "home_control": r"turn (?:on|off)|switch|toggle|turn .+ (?:on|off)",
    "home_devices": r"devices|lights|smart home|tuya|home assistant",
    "list_windows": r"windows|apps|open programs",
    "recall_memory": r"remember|recall|memory|saved",
    "brain2_recall": r"second brain|brain2|playbook|sop",
    "profit_calc": r"margin|profit|markup|breakeven",
    "position_size": r"position size",
    "crm_pipeline": r"pipeline|deals|crm",
    "weekly_patterns": r"patterns",
    "mode_briefing": r"briefing|brief",
}


class ToolMenu(list):
    """Native providers see their unchanged list. OpenCode gets a scoped subset."""
    def __init__(self, tools, request):
        super().__init__(tools)
        self.request = mask_secrets(request)


def proposal_prompt(framed, tools):
    if not isinstance(tools, ToolMenu):
        return framed, {}
    allowed = {t["name"]: t for t in tools if t["name"] in _INTENTS and
               re.search(r"\b(?:" + _INTENTS[t["name"]] + r")\b", tools.request, re.I)}
    if not allowed:
        return framed, {}
    # Keep recalled documents and earlier prompts out of action selection.
    return (
        "You are Zeno. Never operate the computer yourself. For the current request only, "
        "select a single matching Zeno tool. Return ONLY JSON like "
        '{"tool":"list_windows","arguments":{}}. Desktop and home actions require user approval. '
        "Do not guess missing values. For questions needing no tool answer normally, "
        "or ask for missing details. Never claim to have executed a task.\nTools:\n"
        + json.dumps(list(allowed.values()), separators=(",", ":"))
        + "\nRequest:\n" + tools.request, allowed)


def _valid(schema, args):
    props = schema["properties"]
    if not isinstance(args, dict) or args.keys() - props.keys():
        return False
    if any(k not in args for k in schema.get("required", [])):
        return False
    for key, value in args.items():
        kind = props[key]["type"]
        if kind == "string":
            if not isinstance(value, str) or not value.strip() or len(value) > 1500 or mask_secrets(value) != value:
                return False
        elif kind in ("integer", "number"):
            if type(value) not in (float, int) or not -1e12 <= value <= 1e12:
                return False
            if kind == "integer" and type(value) is not int:
                return False
        else:
            return False
    return True


def proposal_result(result, allowed):
    if not allowed:
        return result
    raw = result["content"].strip()
    if raw.startswith(chr(96)*3) and raw.endswith(chr(96)*3):
        raw = raw[3:-3].removeprefix("json").strip()
    if not raw.startswith(("{", "[")):
        return result
    try:
        value = json.loads(raw)
        if not isinstance(value, dict) or set(value) != {"tool", "arguments"}:
            raise ValueError
        name, args = value["tool"], value["arguments"]
        if not isinstance(name, str) or name not in allowed or not _valid(allowed[name]["parameters"], args):
            raise ValueError
        if name == "desktop_control":
            fields = {"wait": {"seconds"}, "click": {"x","y"}, "key": {"key"}, "type": {"text"},
                      "scroll": {"amount"}, "open_url": {"url"}}
            if fields.get(args["do"]) != args.keys() - {"do"}:
                raise ValueError
            if "url" in args and not re.fullmatch(r"https?://[^\s]+", args["url"]):
                raise ValueError
            if not 0 <= args.get("seconds", 0) <= 10 or abs(args.get("amount", 1)) > 100:
                raise ValueError
        if name == "home_control" and (args["action"] not in ("on", "off", "toggle")
                                       or args.get("provider", "home") not in ("home", "tuya")):
            raise ValueError
    except (ValueError, TypeError, RecursionError):
        return dict(result, content="I couldn’t match that to a single action. What should I do first?",
                    clarification=True)
    return dict(result, content="", tool_calls=[{"name": name, "arguments": args}], proposed=True)
