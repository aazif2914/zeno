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


DEPARTMENTS: tuple[Department, ...] = (
    Department("trading", "01", "Trading Desk", "Market research and strategy testing (paper simulation)"),
    Department("content", "02", "Content Studio", "Scripts, video and publishing"),
    Department("ops", "03", "Business Ops", "Workflows, orders and daily operations"),
    Department("software", "04", "Software Dev", "Plan, build, test and deploy tools"),
    Department("research", "05", "Research & Intel", "Markets, trends and new opportunities"),
    Department("growth", "06", "Growth Engine", "Audience, clients and campaigns"),
    Department("central", "Z", "Central Intelligence", "Memory, review, improvement and guardrails"),
)

AGENTS: tuple[Agent, ...] = (
    Agent("trader", "Trader", "trading",
          "Reviews the paper portfolio and tests strategies in simulation. Never trades real money.",
          ("paper portfolio",), approval="simulation_only"),
    Agent("creator", "Creator", "content",
          "Creates promo reels, draft site pages and listing drafts. Publishing is approval-gated.",
          ("promo reel", "site forge", "draft listing"), approval="approval_to_publish"),
    Agent("operator", "Operator", "ops",
          "Runs the daily briefing, store pulse, order desk and scheduler watchers.",
          ("briefing", "store status", "orders")),
    Agent("sales", "Sales", "growth",
          "Reads the supplier vault and order desk and drafts outreach. Sending is approval-gated.",
          ("supplier list", "orders"), approval="approval_to_send"),
    Agent("architect", "Architect", "software",
          "Designs systems, plans projects and summarises codebases before anything is built.",
          ("code summary .",)),
    Agent("builder", "Builder", "software",
          "Writes and tests code through OpenCode delegation. Dev tasks are approval-gated.",
          ("git check .",), approval="approval_to_build"),
    Agent("researcher", "Researcher", "research",
          "Finds competitor prices, market facts, live web research and opportunities with sourced evidence.",
          ("scout", "research", "look up", "competitor", "intel")),
    Agent("marketer", "Marketer", "growth",
          "Plans campaigns and ad budgets from your store data and revenue history.",
          ("ad plan", "intel")),
    Agent("memory", "Memory", "central",
          "Recalls sourced facts, ingests documents and keeps objective outcomes in long-term memory.",
          ("memory about", "learn file", "read pdf")),
    Agent("critic", "Critic", "central",
          "Reviews outputs, verifies numbers against sources and scores each objective.",
          ("store doctor",)),
    Agent("evolver", "Evolver", "central",
          "Turns critic findings into improvement proposals. Proposes only — never deploys itself.",
          (), approval="proposal_only"),
    Agent("guardian", "Guardian", "central",
          "Enforces approvals, permission rules and safety limits on every objective.",
          ("approvals",), approval="policy"),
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
    ("circular", "operator"), ("lesson", "operator"), ("notice", "operator"), ("attendance", "operator"),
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
)


def agent_for_command(command: str) -> str | None:
    low = (command or "").lower().strip()
    for prefix, agent_id in COMMAND_AGENT_PREFIXES:
        if low.startswith(prefix):
            return agent_id
    return None
