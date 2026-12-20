"""Dedicated workspace role modes for Zeno (voice & text switchable).

Supports Default, Business/Founder, Trader, School Management/Teachers, and
Student/Study modes. Modes adjust Zeno's focus, Second Brain domain priority,
and prompt guidance — never overriding safety or approval rules.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from . import config as _cfg
from .config import load_settings, _mutates_settings, _read_json, _write_settings


@dataclass(frozen=True)
class Mode:
    id: str
    label: str
    tagline: str
    domains: tuple[str, ...]
    prompt_hint: str
    quick_commands: tuple[str, ...]
    guide_steps: tuple[str, ...] = ()
    sample_prompts: tuple[str, ...] = ()


MODES: dict[str, Mode] = {
    "default": Mode(
        id="default",
        label="General",
        tagline="Personal companion, laptop & smart-home control, research, and daily planning.",
        domains=("general", "automation"),
        prompt_hint="",
        quick_commands=("briefing", "business mode", "trader mode", "school mode", "student mode", "brain2"),
        guide_steps=(
            "Talk or type naturally — Zeno runs web search, apps, reminders, and smart-home checks.",
            "Switch into a specialized mode anytime by clicking a card above or saying its name.",
            "Save reusable playbooks in Second Brain so every mode gets smarter over time.",
        ),
        sample_prompts=(
            "Give me my daily briefing",
            "Open VS Code on my laptop",
            "Switch to business mode",
        ),
    ),
    "business": Mode(
        id="business",
        label="Business",
        tagline="CRM pipeline, unit economics, marketing playbooks, SOPs, and founder workflows.",
        domains=("business", "ecommerce", "marketing", "automation"),
        prompt_hint=(
            "ACTIVE MODE — BUSINESS & FOUNDER OPS: Think like a sharp operator and business "
            "partner. Prioritize revenue, contribution margin, conversion bottlenecks, CRM follow-ups, "
            "repeatable SOPs, and execution order. Give concrete numbers/checks from provided tools or "
            "Second Brain entries, never fabricate store metrics, and keep publishing/sending/spending "
            "approval-gated. End open-ended strategy answers with one sharp next-action decision."
        ),
        quick_commands=("crm", "deal due", "profit 10 35 2 5", "brain2 list business", "report business", "backup create"),
        guide_steps=(
            "Add leads and clients in the CRM Pipeline with a deal value and next follow-up date.",
            "Store pricing rules, SOPs, and ad playbooks in Second Brain under Business, Ecommerce, or Marketing.",
            "Ask Zeno to check margins, queue workflows, or export a Markdown Business Report.",
        ),
        sample_prompts=(
            "deal due",
            "profit 12 39 2.5 5",
            "Review my CRM pipeline and prioritize today's follow-ups",
        ),
    ),
    "trader": Mode(
        id="trader",
        label="Trader",
        tagline="Position sizing, trade journal, live quotes, and paper backtests (simulation-first).",
        domains=("trading", "business"),
        prompt_hint=(
            "ACTIVE MODE — TRADING DESK: Prioritize capital preservation, position sizing, clear "
            "invalidation (stop loss), reward-to-risk ratio, and disciplined journaling. Live quotes "
            "and backtests are informational/simulation only — never give guaranteed-profit claims and "
            "never place real broker orders without explicit approval. Ask for missing risk inputs "
            "(account size, risk %, stop) before sizing a trade."
        ),
        quick_commands=("risk 10000 1 100 95 112", "journal", "quote BTC", "backtest BTC 9 21", "brain2 list trading", "report trader"),
        guide_steps=(
            "Size every trade with the Risk Calculator before entering (account, risk %, entry, stop).",
            "Log setups in your Trade Journal and close them to track win rate, net PnL, and profit factor.",
            "Save strategy rules and checklists in Second Brain (Trading) for automatic chat recall.",
        ),
        sample_prompts=(
            "quote BTC",
            "backtest BTC 9 21",
            "risk 10000 1 100 95 115",
        ),
    ),
    "school": Mode(
        id="school",
        label="School",
        tagline="Circulars, lesson plans, policy Q&A with citations, attendance summaries, and events.",
        domains=("admin", "academics", "events"),
        prompt_hint=(
            "ACTIVE MODE — SCHOOL MANAGEMENT & TEACHERS: Communicate clearly, respectfully, and "
            "organically with staff, students, and parents. Ground school policies, schedules, and "
            "timetables strictly in uploaded/saved documents with [S#] citations — flag missing details "
            "instead of guessing. Keep circulars, notices, and event plans printable and approval-ready."
        ),
        quick_commands=("notices", "circular <title> | <audience> | <body>", "lesson <subject> | <topic> | <grade>", "brain2 list admin", "report school", "backup create"),
        guide_steps=(
            "Upload handbooks, policies, or timetables into Second Brain (School Admin or Academics).",
            "Draft circulars or 45-minute lesson plans below, then mark them Approved before sharing.",
            "Paste CSV attendance rows (Name,P|A|L) in chat to get instant present/absent totals.",
        ),
        sample_prompts=(
            "notices",
            "lesson Physics | Newton's Laws | 10 | 45",
            "attendance Alice,P; Bob,A; Cara,L; Dan,P",
        ),
    ),
    "student": Mode(
        id="student",
        label="Student",
        tagline="Spaced-repetition flashcards, exam tracking, step-by-step tutoring, and study notes.",
        domains=("study", "academics"),
        prompt_hint=(
            "ACTIVE MODE — STUDENT & EXAM MENTOR: Teach clearly step by step instead of just dumping "
            "answers. Break tough concepts into plain examples, check understanding with one focused "
            "diagnostic question, and turn notes/textbooks into flashcards or revision blocks when useful."
        ),
        quick_commands=("cards", "card due", "exams", "exam add <subject> | <title> | <YYYY-MM-DD>", "brain2 list study", "report student"),
        guide_steps=(
            "Add your upcoming exams and assignments with due dates and priority below.",
            "Create flashcards (or use `card import`) and review due cards daily — Box 1 moves to Box 5.",
            "Ask Zeno to explain weak topics step by step and quiz you before moving on.",
        ),
        sample_prompts=(
            "card due",
            "exams",
            "Quiz me on my weakest topics and explain mistakes step by step",
        ),
    ),
}

MODE_ORDER = ("default", "business", "trader", "school", "student")

_MODE_ALIASES = {
    "default": "default", "normal": "default", "general": "default", "standard": "default", "companion": "default",
    "business": "business", "biz": "business", "founder": "business", "startup": "business",
    "entrepreneur": "business", "company": "business", "ecom": "business", "ecommerce": "business",
    "trader": "trader", "trading": "trader", "market": "trader", "markets": "trader",
    "school": "school", "teacher": "school", "teachers": "school", "admin": "school",
    "principal": "school", "campus": "school", "management": "school",
    "student": "student", "study": "student", "exam": "student", "exams": "student",
    "revision": "student", "tutor": "student",
}

_MODE_SWITCH_RE = re.compile(
    r"^(?:(?:hey|hi|ok|okay)\s+)?(?:zeno[\s,]+)?(?:please\s+)?"
    r"(?:(?:switch|change|go|set|enter|turn\s+on|activate|enable)\s+(?:to\s+|into\s+|my\s+)?)?"
    r"(default|normal|general|standard|companion|business|biz|founder|startup|entrepreneur|company|"
    r"ecom|ecommerce|trader|trading|market|markets|school|teacher|teachers|admin|principal|campus|"
    r"student|study|exam|exams|revision|tutor)\s+mode$"
    r"|^(?:(?:hey|hi|ok|okay)\s+)?(?:zeno[\s,]+)?(?:mode\s+(?:set\s+)?)(default|normal|general|business|founder|trader|trading|school|teacher|student|study)$"
    r"|^(?:exit|leave|stop)\s+mode$",
    re.I,
)


def resolve_mode(raw: str) -> str | None:
    key = (raw or "").strip().lower()
    return _MODE_ALIASES.get(key)


def get_mode(mode_id: str | None = None) -> Mode:
    if mode_id is None:
        raw = str(load_settings().get("active_mode") or "default")
        mode_id = resolve_mode(raw) or "default"
    return MODES.get(mode_id, MODES["default"])


def active_mode_id() -> str:
    return get_mode().id


@_mutates_settings
def set_active_mode(mode_id: str) -> Mode:
    resolved = resolve_mode(mode_id)
    if not resolved:
        raise ValueError("Choose one of: default, business, trader, school, or student.")
    cfg = _read_json(_cfg.CONFIG_DIR / "config.json")
    cfg["active_mode"] = resolved
    _write_settings(cfg)
    return MODES[resolved]


def parse_mode_command(text: str) -> str | None:
    """Return target mode id when text is a direct mode-switch command, else None."""
    cleaned = (text or "").strip().rstrip(".!?").strip()
    if not cleaned:
        return None
    m = _MODE_SWITCH_RE.match(cleaned)
    if not m:
        return None
    token = m.group(1) or m.group(2)
    if not token:
        return "default"
    return resolve_mode(token)


def format_mode_status(current: Mode | None = None) -> str:
    cur = current or get_mode()
    lines = [f"Active mode: {cur.label} ({cur.id}) — {cur.tagline}"]
    lines.append("Switch anytime: " + ", ".join(f"`{m} mode`" for m in MODE_ORDER))
    if cur.quick_commands:
        lines.append("Quick commands: " + " | ".join(cur.quick_commands))
    return "\n".join(lines)


def list_modes_payload() -> list[dict]:
    cur_id = active_mode_id()
    return [
        {
            "id": MODES[mid].id,
            "label": MODES[mid].label,
            "tagline": MODES[mid].tagline,
            "domains": list(MODES[mid].domains),
            "quick_commands": list(MODES[mid].quick_commands),
            "guide_steps": list(MODES[mid].guide_steps),
            "sample_prompts": list(MODES[mid].sample_prompts),
            "active": mid == cur_id,
        }
        for mid in MODE_ORDER
    ]
