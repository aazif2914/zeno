"""Structured tool definitions and dispatcher for Brain.chat() (text & voice)."""
from __future__ import annotations

import json
import re

from .actions import ActionResult

# Only specialist runtimes expose these schemas.
def _agent_schema(name, description, field=None):
    return dict(name=name, description=description, parameters={
        "type":"object", "additionalProperties":False,
        "properties": {field: {"type":"string"}} if field else {},
        "required":[field] if field else []})


AGENT_TOOLS = [
    _agent_schema("gpu_media_job", "Request an approved text-to-video render.", "prompt"),
    _agent_schema("approvals", "Count pending approval requests."),
    _agent_schema("git_check", "Inspect working tree status."),
    _agent_schema("code_summary", "Summarize the current project."),
    _agent_schema("opencode_delegate", "Request approval for an OpenCode task.", "prompt"),
]


CHAT_TOOLS: list[dict] = [
    {
        "name": "recall_memory",
        "description": "Search Zeno's personal SQLite memory for facts, preferences, or ingested documents.",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Topic or keywords to look up in personal memory."},
            },
            "required": ["query"],
        },
    },
    {
        "name": "save_memory",
        "description": "Save a durable personal fact or user preference to Zeno's main memory.",
        "parameters": {
            "type": "object",
            "properties": {
                "fact": {"type": "string", "description": "Concise factual statement to remember."},
                "topic": {"type": "string", "description": "Short topic label."},
            },
            "required": ["fact"],
        },
    },
    {
        "name": "brain2_recall",
        "description": "Search Zeno's linked Second Brain for trading strategies, ecommerce playbooks, marketing frameworks, and business SOPs.",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Keywords or strategy question to search for."},
                "domain": {"type": "string", "description": "Optional domain filter: trading, ecommerce, marketing, business, automation, general."},
            },
            "required": ["query"],
        },
    },
    {
        "name": "brain2_save",
        "description": "Save a trading strategy, ecommerce playbook, marketing insight, or business SOP into Zeno's linked Second Brain.",
        "parameters": {
            "type": "object",
            "properties": {
                "domain": {"type": "string", "description": "trading, ecommerce, marketing, business, automation, or general."},
                "kind": {"type": "string", "description": "strategy, playbook, rule, insight, sop, checklist, or note."},
                "title": {"type": "string", "description": "Short clear title for the knowledge entry."},
                "content": {"type": "string", "description": "Full strategy, rule, steps, or notes to store."},
                "tags": {"type": "string", "description": "Comma-separated keywords/tags."},
            },
            "required": ["domain", "title", "content"],
        },
    },
    {
        "name": "search_web",
        "description": "Search the live internet for up-to-date facts, news, competitors, or documentation.",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Web search query."},
            },
            "required": ["query"],
        },
    },
    {
        "name": "open_app",
        "description": "Launch a desktop application or Chrome profile on the user's laptop.",
        "parameters": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "App name (e.g. chrome, calculator, vscode, notepad, spotify) or 'chrome <profile>'."},
            },
            "required": ["name"],
        },
    },
    {
        "name": "list_windows",
        "description": "List currently open application windows on the user's laptop.",
        "parameters": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "description": "Maximum number of windows to return (default 15)."},
            },
        },
    },
    {
        "name": "desktop_control",
        "description": "Queue an approval-gated laptop UI action (click, type, key, scroll, wait, or open_url).",
        "parameters": {
            "type": "object",
            "properties": {
                "do": {"type": "string", "description": "Action type: click, type, key, scroll, wait, open_url."},
                "x": {"type": "number", "description": "Screen X coordinate (for click)."},
                "y": {"type": "number", "description": "Screen Y coordinate (for click)."},
                "text": {"type": "string", "description": "Text to type (for type)."},
                "key": {"type": "string", "description": "Key or hotkey e.g. enter or ctrl+c (for key)."},
                "seconds": {"type": "number", "description": "Duration for a brief wait, up to 10 seconds."},
                "amount": {"type": "integer", "description": "Scroll amount (for scroll)."},
                "url": {"type": "string", "description": "URL to open (for open_url)."},
            },
            "required": ["do"],
        },
    },
    {
        "name": "home_devices",
        "description": "List configured smart home status and Home Assistant / Tuya devices.",
        "parameters": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "home_control",
        "description": "Queue an approval-gated smart home command (on, off, or toggle) for Home Assistant or Tuya.",
        "parameters": {
            "type": "object",
            "properties": {
                "target": {"type": "string", "description": "Home Assistant entity_id (e.g. light.desk) or Tuya device_id."},
                "action": {"type": "string", "description": "on, off, or toggle."},
                "provider": {"type": "string", "description": "home (Home Assistant, default) or tuya."},
            },
            "required": ["target", "action"],
        },
    },
    {
        "name": "market_quote",
        "description": "Fetch a live crypto or stock price quote (e.g. BTC, ETH, SOL, AAPL).",
        "parameters": {
            "type": "object",
            "properties": {
                "symbol": {"type": "string", "description": "Ticker or crypto symbol."},
            },
            "required": ["symbol"],
        },
    },
    {
        "name": "paper_backtest",
        "description": "Run a moving-average paper trading backtest simulation on historical market data.",
        "parameters": {
            "type": "object",
            "properties": {
                "symbol": {"type": "string", "description": "Ticker or crypto symbol (e.g. BTC, AAPL)."},
                "fast": {"type": "integer", "description": "Fast MA window (default 9)."},
                "slow": {"type": "integer", "description": "Slow MA window (default 21)."},
            },
            "required": ["symbol"],
        },
    },
    {
        "name": "profit_calc",
        "description": "Calculate ecommerce profit, margin %, markup %, and breakeven price.",
        "parameters": {
            "type": "object",
            "properties": {
                "cost": {"type": "number", "description": "Product/COGS cost."},
                "price": {"type": "number", "description": "Selling price."},
                "fees": {"type": "number", "description": "Payment/platform fees (default 0)."},
                "shipping": {"type": "number", "description": "Shipping/fulfillment cost (default 0)."},
            },
            "required": ["cost", "price"],
        },
    },
    {
        "name": "add_reminder",
        "description": "Create a local reminder after a given delay in minutes.",
        "parameters": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "What to remind the user about."},
                "minutes": {"type": "integer", "description": "Delay in minutes (default 10)."},
            },
            "required": ["text"],
        },
    },
    {
        "name": "read_document",
        "description": "Read and index a local PDF, DOCX, or text file into Zeno's memory.",
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Local file path."},
            },
            "required": ["path"],
        },
    },
    {
        "name": "start_workflow",
        "description": "Queue a multi-agent business or automation workflow objective in Zeno's orchestrator.",
        "parameters": {
            "type": "object",
            "properties": {
                "goal": {"type": "string", "description": "Objective or workflow goal to run."},
            },
            "required": ["goal"],
        },
    },
    {
        "name": "switch_mode",
        "description": "Switch Zeno's active workspace role mode (default, business, trader, school, or student).",
        "parameters": {
            "type": "object",
            "properties": {
                "mode": {"type": "string", "description": "default, business, trader, school, or student."},
            },
            "required": ["mode"],
        },
    },
    {
        "name": "crm_pipeline",
        "description": "Inspect the Founder/Business CRM deal pipeline summary and follow-ups due.",
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "name": "crm_add_deal",
        "description": "Add a lead or deal to the Business CRM pipeline.",
        "parameters": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Contact or deal name."},
                "company": {"type": "string", "description": "Company name."},
                "value": {"type": "number", "description": "Estimated deal value."},
                "due_date": {"type": "string", "description": "Next follow-up date (YYYY-MM-DD)."},
                "next_action": {"type": "string", "description": "Next follow-up step."},
            },
            "required": ["name"],
        },
    },
    {
        "name": "position_size",
        "description": "Calculate exact trading risk-based position size and reward-to-risk ratio (planning math only).",
        "parameters": {
            "type": "object",
            "properties": {
                "account": {"type": "number", "description": "Account equity."},
                "risk_pct": {"type": "number", "description": "Percent of account risked per trade."},
                "entry": {"type": "number", "description": "Planned entry price."},
                "stop": {"type": "number", "description": "Stop loss price."},
                "target": {"type": "number", "description": "Optional take profit target price."},
            },
            "required": ["account", "risk_pct", "entry", "stop"],
        },
    },
    {
        "name": "school_draft",
        "description": "Draft and save a school circular/notice or structured lesson plan.",
        "parameters": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "description": "circular or lesson."},
                "title": {"type": "string", "description": "Circular title or lesson topic."},
                "audience": {"type": "string", "description": "Audience (for circular) or grade (for lesson)."},
                "body": {"type": "string", "description": "Circular body text or subject name (for lesson)."},
            },
            "required": ["kind", "title", "audience", "body"],
        },
    },
    {
        "name": "study_cards",
        "description": "Add a flashcard or list due spaced-repetition flashcards for student revision.",
        "parameters": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "description": "add or due."},
                "subject": {"type": "string", "description": "Subject name."},
                "question": {"type": "string", "description": "Flashcard question (for add)."},
                "answer": {"type": "string", "description": "Flashcard answer (for add)."},
            },
            "required": ["action"],
        },
    },
    {
        "name": "export_report",
        "description": "Export a Markdown report for business, trader, school, student, or brain2.",
        "parameters": {
            "type": "object",
            "properties": {
                "section": {"type": "string", "description": "business, trader, school, student, or brain2."},
            },
            "required": ["section"],
        },
    },
    {
        "name": "council_review",
        "description": "Run a 3-angle Council review (Operator, Growth, Risk) grounded in the Second Brain.",
        "parameters": {
            "type": "object",
            "properties": {"topic": {"type": "string", "description": "Decision or question to analyze."}},
            "required": ["topic"],
        },
    },
    {
        "name": "mode_briefing",
        "description": "Get a short spoken-friendly briefing tailored to the active workspace mode.",
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "name": "weekly_patterns",
        "description": "Run local Time Machine analytics over deals, trades, flashcards, and decisions.",
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "name": "decision_log",
        "description": "Log a decision for future outcome review or list open decisions.",
        "parameters": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "description": "add or list."},
                "title": {"type": "string", "description": "Decision title (for add)."},
                "rationale": {"type": "string", "description": "Why this decision was made."},
                "expected_outcome": {"type": "string", "description": "Expected result."},
                "review_date": {"type": "string", "description": "YYYY-MM-DD review date."},
            },
            "required": ["action"],
        },
    },
    {
        "name": "start_simulator",
        "description": "Start an interactive voice/text exam viva, founder pitch, or parent-Q&A simulator.",
        "parameters": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "description": "exam, pitch, or parent."},
                "topic": {"type": "string", "description": "Topic to practice."},
            },
            "required": ["kind"],
        },
    },
    {
        "name": "auto_ingest",
        "description": "Auto-classify and import pasted CSV attendance, trade CSV, study notes, school notice, or URL.",
        "parameters": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "Raw content to classify and import."},
                "subject": {"type": "string", "description": "Optional subject label for study notes."},
            },
            "required": ["text"],
        },
    },
    {
        "name": "news_headlines",
        "description": "Fetch live public RSS news headlines (no API key required).",
        "parameters": {
            "type": "object",
            "properties": {
                "topic": {"type": "string", "description": "Optional topic such as technology, markets, or world."},
            },
        },
    },
    {
        "name": "define_word",
        "description": "Look up a study or business term in Zeno's offline dictionary with fuzzy matching.",
        "parameters": {
            "type": "object",
            "properties": {
                "word": {"type": "string", "description": "Word or term to define."},
            },
            "required": ["word"],
        },
    },
    {
        "name": "run_doctor",
        "description": "Run Zeno's health diagnostic report (runtime, disk, key slots, backups, profiles).",
        "parameters": {"type": "object", "properties": {}},
    },
]

_TOOL_INTENT_RE = re.compile(
    r"\b(?:open|launch|start|close|window|windows|apps|devices|laptop|desktop|click|type|press|hotkey|"
    r"scroll|remind|reminder|schedule|remember|recall|memory|workflow|automate|objective|"
    r"search|look up|google|internet|pdf|docx|document|file|chrome|profile|"
    r"home|smart|light|lights|lamp|fan|ac|switch|tuya|kasa|turn on|turn off|toggle|"
    r"trade|trading|strategy|strategies|btc|eth|sol|crypto|stock|stocks|quote|price|"
    r"backtest|portfolio|paper|market|risk|position size|journal|"
    r"ecommerce|e-commerce|ecom|shopify|woocommerce|store|product|margin|profit|markup|"
    r"breakeven|marketing|ad|ads|campaign|funnel|seo|business|playbook|sop|second brain|brain2|"
    r"mode|crm|deal|deals|pipeline|follow-?up|school|circular|notice|lesson|attendance|"
    r"flashcard|flashcards|quiz|exam|exams|assignment|study|report|backup|"
    r"council|brief|briefing|pattern|patterns|decision|decisions|sim|simulator|viva|pitch|ingest|"
    r"news|headlines|define|definition|doctor|health check|recipes|profiles|artifacts)\b",
    re.I,
)


def needs_tool_support(text: str) -> bool:
    return bool(_TOOL_INTENT_RE.search(text or ""))


def _parse_args(raw_args) -> dict:
    if isinstance(raw_args, dict):
        return raw_args
    if isinstance(raw_args, str) and raw_args.strip():
        try:
            parsed = json.loads(raw_args)
            return parsed if isinstance(parsed, dict) else {}
        except ValueError:
            return {}
    return {}


_PERSONAL_TOOL_REQUESTS = {
    "save_memory": r"remember|save (?:this|that|a fact)|note (?:this|that)",
    "recall_memory": r"recall|remember|check (?:my )?memory|search (?:my )?memory|what (?:did i say|do you (?:know|remember))|do you remember",
    "brain2_save": r"save|remember|note|add",
    "open_app": r"open|launch|start|bring up|pull up",
    "desktop_control": r"click|type|press|scroll|wait|open (?:the )?(?:url|link|https?)",
    "home_control": r"turn|switch|toggle",
    "add_reminder": r"remind|(?:add|set|create) (?:a |my )?reminder",
    "read_document": r"open|learn|ingest|read|index|summarize",
    "start_workflow": r"(?:start|run|build|create|automate) (?:a |my |the )?(?:\w+ )?workflow|objective",
    "switch_mode": r"switch|change|set|use",
    "crm_add_deal": r"(?:add|create|log|save) (?:a |my |the )?(?:new )?deal|log (?:to )?crm",
    "school_draft": r"draft|write|prepare|create",
    "study_cards": r"(?:draft|write|prepare|create|add|make) (?:\w+ ){0,3}(?:flashcards|study cards)",
    "export_report": r"export|save (?:a |this |the )?report",
    "decision_log": r"log|record|remember (?:my |our |this |that )?decision",
    "auto_ingest": r"learn|ingest|add to (?:my )?(?:memory|second brain)",
}


def user_authorized_tool(text: str, name: str, raw_args) -> bool:
    """Check the current user's request independently of model and retrieved data."""
    pattern = _PERSONAL_TOOL_REQUESTS.get(name)
    if pattern is None:
        return True
    # The first request line controls authorization. Treat quoted passages and
    # subsequent pasted lines as data even when they contain imperative verbs.
    lines = (text or "").strip().splitlines()
    request = lines[0].strip() if lines else ""
    prefix = (r"(?:(?:hey\s+)?zeno[, ]+)?(?:(?:can|could|would|will) you\s+|i (?:want|need) you to\s+)?"
              r"(?:please\s+)?")
    if not re.match(prefix + r"(?:" + pattern + r")\b", request, re.I):
        return False
    args = _parse_args(raw_args)
    if name == "read_document":
        path = args.get("path")
        return isinstance(path, str) and bool(path.strip()) and path.lower() in request.lower()
    if name == "desktop_control":
        operation = args.get("do")
        verbs = {"click": "click", "type": "type", "key": "press", "scroll": "scroll",
                 "wait": "wait", "open_url": "open"}
        return isinstance(operation, str) and operation in verbs and bool(
            re.match(prefix + verbs[operation] + r"\b", request, re.I))
    return True


def execute_tool_call(brain, name: str, raw_args) -> str:
    args = _parse_args(raw_args)
    mem = brain.memory
    if name == "approvals":
        return f"{len(mem.pending_approvals())} pending approvals."
    if name in ("git_check","code_summary"):
        from .devtools import code_summarize, git_check
        return str(git_check() if name == "git_check" else code_summarize())
    if name in ("gpu_media_job","opencode_delegate"):
        return ActionResult("Use the specialist approval inbox.", "blocked")
    if name == "recall_memory":
        q = str(args.get("query") or "").strip()
        hits = mem.recall(q, limit=6) if q else []
        if not hits:
            return f"No saved memory matching {q!r}."
        return "\n".join(f"- {h['text']} (source: {h['source']})" for h in hits)
    if name == "save_memory":
        fact = str(args.get("fact") or "").strip()
        topic = str(args.get("topic") or "chat").strip()
        if not fact:
            return "No fact provided."
        from .conversation import redact_command
        if redact_command(fact) != fact or redact_command(topic) != topic:
            return ActionResult("Keep credentials in Connections. I haven’t saved this to memory.", "failed")
        mem.remember(fact, source="chat-tool", topic=topic)
        return f"Saved to personal memory: {fact}"
    if name == "brain2_recall":
        q = str(args.get("query") or "").strip()
        dom = str(args.get("domain") or "").strip() or None
        hits = brain.second_brain.recall(q, domain=dom, limit=6)
        if not hits:
            return f"No Second Brain entries found for {q!r}."
        lines = []
        for h in hits:
            lines.append(f"- #{h['id']} [{h['domain']}/{h['kind']}] {h['title']}: {h['content'][:450]}")
        return "\n".join(lines)
    if name == "brain2_save":
        try:
            eid = brain.second_brain.save(
                domain=str(args.get("domain") or "business"),
                kind=str(args.get("kind") or "note"),
                title=str(args.get("title") or ""),
                content=str(args.get("content") or ""),
                tags=str(args.get("tags") or ""),
                source="chat-tool",
            )
            return f"Saved to Second Brain as #{eid} [{args.get('domain') or 'business'}]: {args.get('title')}"
        except ValueError as exc:
            return ActionResult(str(exc), "failed")
    if name == "search_web":
        from .ecommerce import scout

        q = str(args.get("query") or "").strip()
        rows = scout(q, limit=4) if q else []
        if not rows:
            return f"No web results found for {q!r}."
        return "\n".join(
            f"- {r.get('title', '')}: {r.get('snippet', '')} ({r.get('url', '')})"
            for r in rows[:4]
        )
    if name == "open_app":
        from .workstation import open_app, open_chrome_profile

        target = str(args.get("name") or "").strip()
        if target.lower().startswith("chrome "):
            res = open_chrome_profile(target[7:].strip())
        else:
            res = open_app(mem.resolve_app_alias(target))
        if not res.get("ok"):
            return ActionResult(res.get("detail") or "Could not open app.", "failed")
        return res.get("detail") or "Opened."
    if name == "list_windows":
        from .hands import list_windows

        lim = max(1, min(40, int(args.get("limit") or 15)))
        wins = list_windows(limit=lim)
        if not wins:
            return "No open windows detected (install pygetwindow if running on desktop)."
        return "\n".join(f"- {w.get('title', '(untitled)')}" for w in wins)
    if name == "desktop_control":
        from .hands import describe_action

        action = {"do": str(args.get("do") or "").strip().lower()}
        for k in ("x", "y", "text", "key", "amount", "seconds", "url"):
            if args.get(k) is not None:
                action[k] = args[k]
        if action["do"] == "wait" and (type(action.get("seconds", 1)) not in (float, int)
                                        or not 0 <= action.get("seconds", 1) <= 10):
            return ActionResult("Choose a wait of up to 10 seconds.", "clarify")
        if action["do"] not in ("click", "type", "key", "scroll", "wait", "open_url"):
            return f"Unsupported desktop action: {action['do']!r}"
        return brain._request_approval("desktop_control", describe_action(action), action)
    if name == "home_devices":
        from .smarthome import home_status, list_entities, tuya_devices

        st = home_status()
        parts = [f"Home Assistant: {st['detail']}"]
        if st["configured"]:
            res = list_entities()
            if res.get("ok"):
                parts.extend(f"- {e['entity_id']} ({e['name']}): {e['state']}" for e in res.get("entities", [])[:25])
            else:
                parts.append(str(res.get("detail") or "Could not read entities."))
        tuya = tuya_devices()
        if tuya:
            parts.append("Tuya devices: " + ", ".join(str(d.get("name") or d["id"]) for d in tuya))
        return "\n".join(parts)
    if name == "home_control":
        target = str(args.get("target") or "").strip()
        action = str(args.get("action") or "").strip().lower()
        provider = str(args.get("provider") or "home").strip().lower()
        if not target or action not in ("on", "off", "toggle"):
            return "Provide a device/entity target and action (on, off, or toggle)."
        if provider == "tuya":
            return brain._request_approval(
                "iot_action",
                f"Turn Tuya {target} {action}",
                {"op": "tuya", "device": target, "action": action},
            )
        return brain._request_approval(
            "iot_action",
            f"Turn {target} {action}",
            {"op": "home", "entity": target, "action": action},
        )
    if name == "market_quote":
        from .market import fetch_quote

        sym = str(args.get("symbol") or "").strip()
        if not sym:
            return "No symbol provided."
        res = fetch_quote(sym)
        if not res.get("ok"):
            return str(res.get("detail") or f"Quote unavailable for {sym}.")
        return f"{res['symbol']}: {res['price']} (source: {res['source']}, live)"
    if name == "paper_backtest":
        from .market import backtest

        sym = str(args.get("symbol") or "").strip()
        if not sym:
            return "No symbol provided."
        fast = max(2, int(args.get("fast") or 9))
        slow = max(fast + 1, int(args.get("slow") or 21))
        res = backtest(sym, fast, slow)
        if not res.get("ok"):
            return str(res.get("detail") or f"Backtest unavailable for {sym}.")
        return (
            f"Paper backtest {res['symbol']} ({res['source']}, {res['bars']} bars, "
            f"{res['trades']} trades): {res['start_equity']} -> {res['final_equity']} "
            f"({res['return_pct']}%). Simulation only."
        )
    if name == "profit_calc":
        from .ecommerce import profit

        try:
            cost = float(args.get("cost") or 0)
            price = float(args.get("price") or 0)
            fees = float(args.get("fees") or 0)
            shipping = float(args.get("shipping") or 0)
        except (TypeError, ValueError):
            return "cost, price, fees, and shipping must be numbers."
        try:
            r = profit(cost, price, fees=fees, shipping=shipping)
        except ValueError as error:
            return f"Could not calculate profit. {error}"
        return (
            f"Margin: {r['margin']} ({r['margin_pct']}%), markup: {r['markup_pct']}%, "
            f"breakeven price: {r['breakeven_price']}."
        )
    if name == "add_reminder":
        from .workstation import add_reminder

        what = str(args.get("text") or "").strip()
        mins = max(1, int(args.get("minutes") or 10))
        if not what:
            return ActionResult("No reminder text provided.", "failed")
        item = add_reminder(what, mins * 60)
        return ActionResult(f"Reminder set for {mins} minute(s): {item['text']}", "done")
    if name == "read_document":
        from .office import ingest_document

        res = ingest_document(mem, str(args.get("path") or ""))
        if not res.get("ok"):
            return ActionResult(res.get("detail") or "Could not read document.", "failed")
        return f"{res['detail']}\nPreview: {res.get('preview', '')}"
    if name == "start_workflow":
        from .orchestrator import start_objective

        goal = str(args.get("goal") or "").strip()
        if not goal:
            return ActionResult("No workflow goal provided.", "failed")
        oid = start_objective(brain, goal)
        return ActionResult(f"Workflow #{oid} queued for: {goal}", "queued")
    if name == "switch_mode":
        from .modes import set_active_mode

        try:
            mode = set_active_mode(str(args.get("mode") or "default"))
            if mode.id in ("school", "student"):
                brain.second_brain.seed_pack(mode.id)
            return f"Switched to {mode.label} mode: {mode.tagline}"
        except ValueError as exc:
            return str(exc)
    if name == "crm_pipeline":
        ds = brain.suite.deal_summary()
        due = brain.suite.deal_due()[:5]
        due_txt = "; ".join(f"#{d['id']} {d['name']} ({d['due_date']})" for d in due) or "none"
        return (
            f"CRM: {ds['total']} deals | open value {ds['open_value']} | won {ds['won_value']} | "
            f"due follow-ups: {ds['due_today']} ({due_txt})."
        )
    if name == "crm_add_deal":
        try:
            did = brain.suite.deal_add(
                str(args.get("name") or ""),
                str(args.get("company") or ""),
                float(args.get("value") or 0),
                str(args.get("due_date") or ""),
                str(args.get("next_action") or ""),
            )
            return f"Deal #{did} added: {args.get('name')}"
        except (TypeError, ValueError) as exc:
            return ActionResult(str(exc), "failed")
    if name == "position_size":
        from .suites import position_size

        try:
            r = position_size(
                float(args.get("account") or 0),
                float(args.get("risk_pct") or 0),
                float(args.get("entry") or 0),
                float(args.get("stop") or 0),
                float(args["target"]) if args.get("target") is not None else None,
            )
        except (TypeError, ValueError):
            return "All position_size arguments must be numeric."
        if not r.get("ok"):
            return str(r.get("detail"))
        rr = f", R:R {r['risk_reward']}" if "risk_reward" in r else ""
        return (
            f"{r['side'].title()} size: {r['units']} units (value {r['position_value']}), "
            f"risk {r['risk_amount']} ({r['risk_pct']}%){rr}."
        )
    if name == "school_draft":
        from .suites import draft_circular, draft_lesson_plan

        kind = str(args.get("kind") or "circular").strip().lower()
        title = str(args.get("title") or "").strip()
        audience = str(args.get("audience") or "All").strip()
        body = str(args.get("body") or "").strip()
        if kind == "lesson":
            text = draft_lesson_plan(body, title, audience)
            nid = brain.suite.notice_save("lesson", f"{body}: {title}", f"Grade {audience}", text)
            return f"Saved lesson plan #{nid}:\n{text}"
        text = draft_circular(title, audience, body)
        nid = brain.suite.notice_save("circular", title, audience, text)
        return f"Saved draft circular #{nid}:\n{text}"
    if name == "study_cards":
        act = str(args.get("action") or "due").strip().lower()
        subj = str(args.get("subject") or "").strip() or None
        if act == "add":
            try:
                cid = brain.suite.card_add(subj or "General", str(args.get("question") or ""), str(args.get("answer") or ""))
                return f"Flashcard #{cid} added."
            except ValueError as exc:
                return ActionResult(str(exc), "failed")
        due = brain.suite.card_due(subject=subj, limit=5)
        if not due:
            return "No flashcards due right now."
        return "\n".join(f"- #{c['id']} [{c['subject']}] {c['question']} -> {c['answer']}" for c in due)
    if name == "export_report":
        from .backup import export_report_markdown

        sec = str(args.get("section") or "business").strip().lower()
        body = brain.suite.report_markdown(sec, second_brain=brain.second_brain)
        if str(brain.memory.db_path) == ":memory:":
            return body
        res = export_report_markdown(f"Zeno {sec.title()} Report", body, out_dir=brain.memory.db_path.parent / "reports")
        return f"Report saved to {res['path']} ({res['bytes']} bytes)."
    if name == "council_review":
        from .council import run_council
        from .modes import get_mode

        res = run_council(str(args.get("topic") or ""), second_brain=brain.second_brain, preferred_domains=get_mode().domains)
        return res["reply"] if res.get("ok") else str(res.get("detail") or "Council unavailable.")
    if name == "mode_briefing":
        from .modes import active_mode_id

        return brain.suite.briefing_text(active_mode_id(), second_brain=brain.second_brain)
    if name == "weekly_patterns":
        from .insights import analyze_patterns

        return analyze_patterns(brain.suite)["summary"]
    if name == "decision_log":
        act = str(args.get("action") or "list").strip().lower()
        if act == "add":
            try:
                did = brain.suite.decision_add(
                    str(args.get("title") or ""),
                    str(args.get("rationale") or ""),
                    str(args.get("expected_outcome") or ""),
                    str(args.get("review_date") or ""),
                )
                return f"Decision #{did} logged."
            except ValueError as exc:
                return ActionResult(str(exc), "failed")
        rows = brain.suite.decision_list(limit=15)
        if not rows:
            return "No decisions logged yet."
        return "\n".join(f"- #{d['id']} [{d['status']}] {d['title']} (review: {d['review_date'] or 'unset'})" for d in rows)
    if name == "start_simulator":
        return brain.simulator.start(
            str(args.get("kind") or "exam"),
            str(args.get("topic") or ""),
            second_brain=brain.second_brain,
        )
    if name == "auto_ingest":
        from .ingest_router import auto_ingest

        res = auto_ingest(
            str(args.get("text") or ""),
            subject=str(args.get("subject") or "General"),
            second_brain=brain.second_brain,
            suite=brain.suite,
        )
        return str(res.get("detail") or "Could not ingest content.")
    if name == "news_headlines":
        from .utilities import news_headlines

        res = news_headlines(str(args.get("topic") or "world"), limit=5)
        if not res.get("ok"):
            return str(res.get("detail") or "Could not fetch headlines.")
        return "\n".join(f"- {i['title']} ({i['url']})" for i in res.get("items", [])) or "No headlines found."
    if name == "define_word":
        from .utilities import define_word

        res = define_word(str(args.get("word") or ""))
        return f"{res['word']}: {res['definition']}" if res.get("ok") else str(res.get("detail") or "Not found.")
    if name == "run_doctor":
        from .doctor import format_doctor, run_doctor

        data_dir = brain.memory.db_path.parent if str(brain.memory.db_path) != ":memory:" else None
        return format_doctor(run_doctor(brain, data_dir=data_dir))
    return f"Unknown tool: {name}"
