"""Workflow registry: twelve specialist roles in six departments.

Original role definitions for ZENO. Each agent names the existing Brain
commands it may use; the orchestrator (orchestrator.py) assigns tasks to
agents and records every run in the audit log, which is what the dashboard
Workflows view displays. An agent with no
audit rows simply shows as idle.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Department:
    id: str
    number: str
    name: str
    tagline: str


@dataclass(frozen=True)
class Agent:
    id: str
    name: str
    department: str
    mission: str
    commands: tuple[str, ...] = ()
    # auto: read/draft work may run immediately.
    # approval_*: side-effecting work is queued for the Boss (see orchestrator).
    approval: str = "auto"
    tools: tuple[str, ...] = ()
    memory_domain: str = "general"
    playbook_id: str = ""


DEPARTMENTS: tuple[Department, ...] = (
    Department("trading", "01", "Trading Desk", "Market research and strategy testing (paper simulation)"),
    Department("content", "02", "Content Studio", "Scripts, video and publishing"),
    Department("ops", "03", "Business Ops", "Workflows, orders and daily operations"),
    Department("software", "04", "Software Dev", "Plan, build, test and deploy tools"),
    Department("research", "05", "Research & Intel", "Markets, trends and new opportunities"),
    Department("growth", "06", "Growth Engine", "Audience, clients and campaigns"),
    Department("school", "07", "School Desk", "Circulars, syllabus, parent notes and substitutes"),
    Department("central", "Z", "Central Intelligence", "Memory, review, improvement and guardrails"),
)

AGENTS: tuple[Agent, ...] = (
    Agent("trader", "Trader", "trading",
          "Reviews the paper portfolio and tests strategies in simulation. Never trades real money.",
          ("paper portfolio",), approval="simulation_only",
          tools=('market_quote', 'paper_backtest', 'position_size', 'profit_calc', 'search_web', 'brain2_recall', 'brain2_save'), memory_domain="trading", playbook_id="trader"),
    Agent("creator", "Creator", "content",
          "Creates promo reels, draft site pages and listing drafts. Publishing is approval-gated.",
          ("promo reel", "site forge", "draft listing"), approval="approval_to_publish",
          tools=('search_web', 'brain2_recall', 'brain2_save', 'gpu_media_job'), memory_domain="content", playbook_id="creator"),
    Agent("operator", "Operator", "ops",
          "Runs the daily briefing, store pulse, order desk and scheduler watchers.",
          ("briefing", "store status", "orders"),
          tools=('add_reminder', 'list_windows', 'home_devices', 'open_app', 'start_workflow', 'run_doctor', 'mode_briefing'), memory_domain="ops", playbook_id="operator"),
    Agent("sales", "Sales", "growth",
          "Reads the supplier vault and order desk and drafts outreach. Sending is approval-gated.",
          ("supplier list", "orders"), approval="approval_to_send",
          tools=('crm_pipeline', 'crm_add_deal', 'profit_calc', 'add_reminder', 'brain2_recall', 'brain2_save'), memory_domain="sales", playbook_id="sales"),
    Agent("architect", "Architect", "software",
          "Designs systems, plans projects and summarises codebases before anything is built.",
          ("code summary .",),
          tools=('read_document', 'search_web', 'brain2_recall', 'brain2_save', 'code_summary'), memory_domain="software", playbook_id="architect"),
    Agent("builder", "Builder", "software",
          "Writes and tests code through OpenCode delegation. Dev tasks are approval-gated.",
          ("git check .",), approval="approval_to_build",
          tools=('read_document', 'git_check', 'opencode_delegate'), memory_domain="software", playbook_id="builder"),
    Agent("researcher", "Researcher", "research",
          "Finds competitor prices, market facts, live web research and opportunities with sourced evidence.",
          ("scout", "research", "look up", "competitor", "intel"),
          tools=('search_web', 'news_headlines', 'read_document', 'define_word', 'auto_ingest', 'brain2_recall', 'brain2_save'), memory_domain="research", playbook_id="researcher"),
    Agent("marketer", "Marketer", "growth",
          "Plans campaigns and ad budgets from your store data and revenue history.",
          ("ad plan", "intel"),
          tools=('search_web', 'news_headlines', 'profit_calc', 'brain2_recall', 'brain2_save'), memory_domain="marketing", playbook_id="marketer"),
    Agent("memory", "Memory", "central",
          "Recalls sourced facts, ingests documents and keeps objective outcomes in long-term memory.",
          ("memory about", "learn file", "read pdf")),
    Agent("critic", "Critic", "central",
          "Reviews outputs, verifies numbers against sources and scores each objective.",
          ("store doctor",),
          tools=('profit_calc', 'read_document', 'brain2_recall', 'decision_log'), memory_domain="qa", playbook_id="critic"),
    Agent("evolver", "Evolver", "central",
          "Turns critic findings into improvement proposals. Proposes only — never deploys itself.",
          (), approval="proposal_only"),
    Agent("guardian", "Guardian", "central",
          "Enforces approvals, permission rules and safety limits on every objective.",
          ("approvals",), approval="policy",
          tools=('approvals',), memory_domain="policy", playbook_id="guardian"),
    Agent("school", "School", "school",
          "Drafts circulars and parent notes, tracks syllabus coverage, finds substitutes and summarizes attendance.",
          ("parent notes", "syllabus", "substitute", "attendance"), approval="approval_to_send",
          tools=('school_draft', 'study_cards', 'read_document', 'brain2_recall', 'brain2_save'), memory_domain="school", playbook_id="school"),
)

AGENT_BY_ID = {a.id: a for a in AGENTS}
DEPARTMENT_BY_ID = {d.id: d for d in DEPARTMENTS}


def agents_by_department(department_id: str) -> list[Agent]:
    return [a for a in AGENTS if a.department == department_id]


# Standalone Brain commands are credited to the agent that owns them, so the
# Army status reflects direct commands as well as orchestrated objectives.
COMMAND_AGENT_PREFIXES: tuple[tuple[str, str], ...] = (
    ("paper", "trader"), ("quote", "trader"), ("trade", "trader"), ("backtest", "trader"),
    ("history", "trader"), ("broker", "trader"),
    ("promo reel", "creator"), ("site forge", "creator"), ("draft listing", "creator"),
    ("instagram reel", "creator"), ("instagram post", "creator"),
    ("briefing", "operator"), ("store status", "operator"), ("store doctor", "operator"),
    ("orders", "operator"), ("order set", "operator"),
    ("supplier", "sales"), ("leads", "sales"), ("lead add", "sales"),
    ("crm", "sales"), ("deal", "sales"),
    ("risk", "trader"), ("journal", "trader"),
    ("circular", "school"), ("lesson", "school"), ("notice", "school"), ("attendance", "school"),
    ("parent notes", "school"), ("syllabus", "school"), ("substitute", "school"),
    ("card", "memory"), ("exam", "memory"), ("report", "operator"), ("backup", "guardian"),
    ("council", "critic"), ("patterns", "critic"), ("decision", "operator"),
    ("sim", "memory"), ("auto ingest", "memory"), ("print", "creator"), ("desk setup", "operator"),
    ("ad plan", "marketer"), ("ad insights", "marketer"),
    ("code summary", "architect"), ("git check", "builder"), ("dev task", "builder"),
    ("deploy", "builder"),
    ("scout", "researcher"), ("competitor", "researcher"), ("intel", "researcher"),
    ("memory about", "memory"), ("remember", "memory"), ("privacy", "memory"), ("purge", "memory"),
    ("brain2", "memory"), ("second brain", "memory"),
    ("approvals", "guardian"), ("approve", "guardian"), ("deny", "guardian"),
    ("autonomy", "guardian"), ("proactive", "critic"), ("clipboard sentry", "critic"),
    ("circuit", "builder"), ("forge skill", "builder"), ("skill run", "builder"), ("skills", "builder"),
    ("mcp", "builder"), ("update", "guardian"), ("self heal", "critic"), ("heal status", "critic"),
    ("doctor", "critic"), ("recipe", "operator"), ("profile", "guardian"), ("news", "researcher"),
    ("define", "memory"), ("is down", "operator"), ("uptime", "operator"), ("audio brief", "creator"),
    ("export obsidian", "memory"), ("export jsonl", "memory"), ("price watch", "sales"), ("artifacts", "operator"),
    ("office", "creator"), ("spotify", "creator"),
    ("home", "operator"), ("calendar", "operator"), ("discord", "operator"),
    ("route", "researcher"),
    ("invoice", "sales"), ("send email", "sales"), ("followup", "sales"), ("payment", "sales"),
    ("call", "operator"), ("reorder", "operator"), ("books export", "operator"),
    ("night prep", "operator"), ("good night", "operator"), ("goodnight", "operator"),
    ("receptionist", "operator"),
    ("premarket", "trader"), ("autotrader", "trader"), ("tradebook", "trader"), ("open risk", "trader"),
    ("inspect site", "researcher"),
    ("launch squad", "marketer"),
    ("self upgrade", "builder"), ("upgrade yourself", "builder"),
    ("agy task", "builder"), ("antigravity task", "builder"),
    ("coding status", "architect"), ("dev status", "architect"),
    ("days cover", "operator"), ("purchase order", "operator"), ("po draft", "operator"),
    ("triage", "operator"),
    ("template fill", "operator"), ("templates", "operator"),
    ("queue post", "creator"), ("content queue", "creator"), ("queue list", "creator"),
    ("flow", "operator"), ("flows", "operator"),
    ("clean preview", "operator"), ("clean pc", "operator"),
    ("summarize", "researcher"),
    ("unit econ", "sales"), ("discount impact", "sales"), ("ccc", "operator"),
    ("reorder qty", "operator"), ("mer", "marketer"), ("abc", "operator"),
    ("scorecard", "operator"),
    ("repurpose", "creator"), ("seed playbooks", "memory"),
    ("today summary", "operator"), ("activity today", "operator"),
    ("alerts check", "operator"),
)


def agent_for_command(command: str) -> str | None:
    low = (command or "").lower().strip()
    for prefix, agent_id in COMMAND_AGENT_PREFIXES:
        if low == prefix or low.startswith(prefix + " ") or low.startswith(prefix + ":"):
            return agent_id
    return None


def agent_lane(agent: Agent) -> str:
    """Return simplified 3-lane trust label: auto | approval | escalate."""
    if agent.approval in ("policy",):
        return "escalate"
    if agent.approval in ("approval_to_publish", "approval_to_send", "approval_to_build"):
        return "approval"
    return "auto"


_STATE_FILE = "agents_state.json"
_PROTECTED_AGENTS = frozenset({"guardian"})


def _state_path(data_dir=None):
    from pathlib import Path
    from . import config as _cfg

    if data_dir is not None:
        return Path(data_dir) / _STATE_FILE
    try:
        from .profiles import profile_data_dir

        return profile_data_dir() / _STATE_FILE
    except Exception:
        return _cfg.DATA_DIR / _STATE_FILE


def load_agents_state(*, data_dir=None) -> dict:
    """Load persisted per-profile paused agent IDs (missing/corrupt -> all on)."""
    import json

    path = _state_path(data_dir)
    base = {"disabled": [], "updated_at": ""}
    if not path.is_file():
        return base
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return base
    if not isinstance(raw, dict):
        return base
    disabled = raw.get("disabled")
    if isinstance(disabled, list):
        base["disabled"] = sorted({
            str(aid).strip().lower()
            for aid in disabled
            if str(aid).strip().lower() in AGENT_BY_ID
            and str(aid).strip().lower() not in _PROTECTED_AGENTS
        })
    base["updated_at"] = str(raw.get("updated_at") or "")
    return base


def set_agent_enabled(agent_id: str, enabled: bool, *, data_dir=None) -> dict:
    """Persist ON/OFF state for one specialist agent atomically."""
    import datetime
    import json
    from pathlib import Path
    from tempfile import NamedTemporaryFile

    aid = (agent_id or "").strip().lower()
    if aid not in AGENT_BY_ID:
        raise ValueError(f"Unknown agent '{aid}'.")
    if not enabled and aid in _PROTECTED_AGENTS:
        raise ValueError("Guardian cannot be paused because it enforces approvals.")
    state = load_agents_state(data_dir=data_dir)
    disabled = set(state["disabled"])
    if enabled:
        disabled.discard(aid)
    else:
        disabled.add(aid)
    state["disabled"] = sorted(disabled)
    state["updated_at"] = datetime.datetime.now().isoformat(timespec="seconds")
    path = _state_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as tmp:
        pending = Path(tmp.name)
        try:
            json.dump(state, tmp, indent=2)
        except Exception:
            tmp.close()
            pending.unlink(missing_ok=True)
            raise
    try:
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)
    return {"ok": True, "id": aid, "enabled": bool(enabled), "disabled": state["disabled"]}


def is_agent_enabled(agent_id: str | None, *, data_dir=None) -> bool:
    if not agent_id:
        return True
    aid = agent_id.strip().lower()
    if aid in _PROTECTED_AGENTS:
        return True
    return aid not in load_agents_state(data_dir=data_dir)["disabled"]


def agents_overview(*, data_dir=None) -> list[dict]:
    """UI-ready list of all specialist agents with real ON/OFF and trust lane."""
    disabled = set(load_agents_state(data_dir=data_dir)["disabled"])
    items = []
    for a in AGENTS:
        dept = DEPARTMENT_BY_ID.get(a.department)
        items.append({
            "id": a.id,
            "name": a.name,
            "department": dept.name if dept else a.department,
            "department_id": a.department,
            "mission": a.mission, "tools": list(a.tools), "memory_domain": a.memory_domain, "playbook_id": a.playbook_id,
            "approval": a.approval,
            "lane": agent_lane(a),
            "enabled": a.id not in disabled,
            "protected": a.id in _PROTECTED_AGENTS,
        })
    return items


import re as _re

_ESCALATION_RULES: tuple[tuple[str, _re.Pattern[str]], ...] = (
    (
        "medical_emergency",
        _re.compile(r"\b(burst pipe|gas leak|fire|chest pain|can'?t breathe|emergency|call 911|call 112|ambulance)\b", _re.I),
    ),
    (
        "legal_tax_send",
        _re.compile(r"\b(send|email|call|reply|tell|promise)\b.{0,80}\b(legal advice|sue|lawsuit|tax advice|medical advice|diagnosis|prescription)\b", _re.I),
    ),
    (
        "custom_pricing_commit",
        _re.compile(r"\b(send|email|call|reply|promise|guarantee)\b.{0,80}\b(discount|custom price|special pricing|refund guarantee|guaranteed return)\b", _re.I),
    ),
)


def check_escalation(text: str) -> tuple[bool, str]:
    """Return ``(True, reason)`` for high-stakes requests that must go to a human."""
    raw = (text or "").strip()
    if not raw:
        return False, ""
    for tag, pat in _ESCALATION_RULES:
        if pat.search(raw):
            reasons = {
                "medical_emergency": "Potential emergency detected — please contact emergency services or handle this directly right now.",
                "legal_tax_send": "This involves legal, medical, or tax advice for another person. Escalated to you for human review — nothing was sent.",
                "custom_pricing_commit": "This commits custom pricing, discounts, or guarantees externally. Escalated to you for human approval — nothing was sent.",
            }
            return True, reasons[tag]
    return False, ""
