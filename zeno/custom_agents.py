"""User-creatable custom specialist agents (local JSON store).

Lets the Boss expand ZenO's team beyond the 13 built-in specialists with
1-click curated agent packs or fully custom agents. Custom agents:
  - Appear as real orbiting 3D spheres on the Command Constellation
  - Participate in War Room debates alongside built-in specialists
  - Can deploy their own Worker Bots (via agent_bots.py)
  - Support pause/resume and Undo-safe removal
"""
from __future__ import annotations

import datetime
import json
import re
import uuid
from pathlib import Path
from tempfile import NamedTemporaryFile

from . import config as _cfg

_STORE_FILE = "custom_agents.json"
_MAX_CUSTOM = 24

COLOR_PALETTE: dict[str, list[int]] = {
    "#3dff9a": [61, 255, 154],
    "#5cc8ff": [92, 200, 255],
    "#b08dff": [176, 141, 255],
    "#ffbe6b": [255, 190, 107],
    "#ff7ea8": [255, 126, 168],
    "#55ead4": [85, 234, 212],
    "#7aa2ff": [122, 162, 255],
    "#a3ff7a": [163, 255, 122],
    "#ff9f6e": [255, 159, 110],
    "#f472d0": [244, 114, 208],
}

AGENT_TEMPLATES: list[dict] = [
    {
        "name": "Legal Reviewer",
        "department": "central",
        "role": "Contracts & Risk",
        "color": "#ff9f6e",
        "mission": "Reviews contracts, NDAs, terms, and policy wording to flag red-flag clauses for human legal counsel. Never gives binding legal advice.",
        "cues": ["contract", "nda", "legal", "clause", "terms", "policy", "agreement"],
    },
    {
        "name": "Finance & Tax",
        "department": "trading",
        "role": "Cash Flow & Margins",
        "color": "#ffbe6b",
        "mission": "Tracks unit economics, runway, cash conversion, invoice aging, and tax prep checklists clearly. Flags final tax filings for a CPA.",
        "cues": ["tax", "gst", "cashflow", "runway", "margin", "profit", "expense", "accounting"],
    },
    {
        "name": "Customer Support",
        "department": "ops",
        "role": "Tickets & Care",
        "color": "#55ead4",
        "mission": "Drafts empathetic, calm customer support replies for delays, returns, and complaints while protecting brand trust and owner boundaries.",
        "cues": ["ticket", "support", "complaint", "refund", "late", "delay", "shipping", "buyer"],
    },
    {
        "name": "Product Manager",
        "department": "software",
        "role": "Specs & Roadmap",
        "color": "#7aa2ff",
        "mission": "Turns ideas into crisp PRDs, user stories, acceptance criteria, and prioritized weekly roadmaps with honest scope cuts.",
        "cues": ["roadmap", "prd", "feature", "spec", "mvp", "sprint", "backlog", "product"],
    },
    {
        "name": "Video Producer",
        "department": "content",
        "role": "Reels & Storyboards",
        "color": "#f472d0",
        "mission": "Plans high-retention hooks, shot lists, edit pacing, captions, and visual beats for Instagram Reels and YouTube Shorts.",
        "cues": ["storyboard", "edit", "reel", "shorts", "broll", "thumbnail", "retention", "video"],
    },
    {
        "name": "SEO & Copywriter",
        "department": "growth",
        "role": "Conversion & Search",
        "color": "#b08dff",
        "mission": "Writes sharp landing-page copy, headlines, product descriptions, and SEO keyword outlines designed to convert without fluff.",
        "cues": ["seo", "headline", "landing", "copy", "keyword", "blog", "funnel", "conversion"],
    },
    {
        "name": "Supply Chain",
        "department": "ops",
        "role": "Vendors & Inventory",
        "color": "#5cc8ff",
        "mission": "Evaluates suppliers, lead times, MOQs, reorder points, and backup vendors so stockouts and quality drops never surprise the Boss.",
        "cues": ["supplier", "vendor", "moq", "inventory", "restock", "freight", "warehouse", "wholesale"],
    },
    {
        "name": "Data Analyst",
        "department": "research",
        "role": "KPIs & Cohorts",
        "color": "#a3ff7a",
        "mission": "Breaks down KPIs, ROAS, CAC, churn, AOV, and experiment results with candid insights and concrete next tests.",
        "cues": ["kpi", "metric", "cohort", "churn", "roas", "cac", "aov", "analytics", "dashboard"],
    },
    {
        "name": "HR & Recruiting",
        "department": "ops",
        "role": "Hiring & Culture",
        "color": "#ff7ea8",
        "mission": "Drafts sharp role scorecards, interview questions, contractor briefs, and clear onboarding checklists.",
        "cues": ["hire", "hiring", "resume", "interview", "candidate", "intern", "onboard", "contractor"],
    },
    {
        "name": "Coach & Habits",
        "department": "central",
        "role": "Focus & Recovery",
        "color": "#3dff9a",
        "mission": "Helps protect sleep, energy, focus blocks, and sustainable daily routines so the Boss stays sharp without burning out.",
        "cues": ["habit", "workout", "fitness", "sleep", "energy", "burnout", "routine", "focus"],
    },
]


def _store_path(data_dir: Path | None = None) -> Path:
    if data_dir is not None:
        return Path(data_dir) / _STORE_FILE
    try:
        from .profiles import profile_data_dir

        return profile_data_dir() / _STORE_FILE
    except Exception:
        return _cfg.DATA_DIR / _STORE_FILE


def _now_iso() -> str:
    return datetime.datetime.now().isoformat(timespec="seconds")


def _load(data_dir: Path | None = None) -> dict:
    path = _store_path(data_dir)
    if not path.is_file():
        return {"agents": [], "updated_at": ""}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict) and isinstance(raw.get("agents"), list):
            return {"agents": raw["agents"][-_MAX_CUSTOM:], "updated_at": str(raw.get("updated_at") or "")}
    except Exception:
        pass
    return {"agents": [], "updated_at": ""}


def _save(store: dict, data_dir: Path | None = None) -> None:
    path = _store_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"agents": list(store.get("agents") or [])[-_MAX_CUSTOM:], "updated_at": _now_iso()}
    with NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as tmp:
        pending = Path(tmp.name)
        try:
            json.dump(payload, tmp, indent=2)
        except Exception:
            tmp.close()
            pending.unlink(missing_ok=True)
            raise
    try:
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)


def _slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (name or "agent").lower()).strip("-")[:28]
    return f"custom-{s or uuid.uuid4().hex[:6]}"


def _rgb_for_hex(hex_col: str) -> list[int]:
    c = (hex_col or "#3dff9a").strip().lower()
    if c in COLOR_PALETTE:
        return list(COLOR_PALETTE[c])
    if re.fullmatch(r"#[0-9a-f]{6}", c):
        return [int(c[1:3], 16), int(c[3:5], 16), int(c[5:7], 16)]
    return [92, 200, 255]


def _extract_cues(name: str, mission: str, explicit: list[str] | None = None) -> list[str]:
    if explicit:
        out = [re.sub(r"[^a-z0-9 ]", "", str(x).lower()).strip() for x in explicit]
        return [x for x in out if len(x) >= 2][:10]
    stop = {"the", "and", "for", "with", "that", "this", "from", "your", "into", "help", "helps", "never", "drafts", "reviews", "keeps"}
    words = re.findall(r"[a-z]{3,}", f"{name} {mission}".lower())
    seen: list[str] = []
    for w in words:
        if w not in stop and w not in seen:
            seen.append(w)
        if len(seen) >= 8:
            break
    return seen


def list_custom_agents(*, data_dir: Path | None = None) -> list[dict]:
    return list(_load(data_dir)["agents"])


def get_custom_agent(agent_id: str, *, data_dir: Path | None = None) -> dict | None:
    aid = str(agent_id or "").strip().lower()
    return next((a for a in _load(data_dir)["agents"] if a.get("id") == aid), None)


def add_custom_agent(
    name: str,
    mission: str,
    *,
    department: str = "research",
    role: str = "",
    color: str = "#5cc8ff",
    cues: list[str] | None = None,
    lane: str = "auto",
    show_orb: bool = True,
    tools=None, playbook_id=None, memory_domain=None,
    data_dir: Path | None = None,
) -> dict:
    from .agents import AGENT_BY_ID
    template = playbook_id or {"trading":"trader","growth":"marketer","content":"creator",
                              "ops":"operator","software":"architect","school":"school"}.get(department,"researcher")
    role_template = AGENT_BY_ID.get(template)
    if not role_template or not role_template.playbook_id:
        raise ValueError("Choose a built-in playbook.")
    if tools is None:
        tools = []
    if not isinstance(tools,(tuple,list)) or not set(tools).issubset(role_template.tools):
        raise ValueError("Tools must belong to this playbook.")
    if memory_domain and memory_domain != role_template.memory_domain:
        raise ValueError("Use the playbook's memory domain.")
    clean_name = re.sub(r"\s+", " ", str(name or "")).strip()[:40]
    clean_mission = str(mission or "").strip()[:500]
    if not clean_name:
        raise ValueError("Give the agent a name.")
    if not clean_mission:
        raise ValueError("Describe what this agent should handle.")
    valid_depts = {"trading", "content", "ops", "software", "research", "growth", "school", "central"}
    dept = str(department or "research").strip().lower()
    if dept not in valid_depts:
        dept = "research"
    valid_lanes = {"auto", "approval", "escalate"}
    ln = str(lane or "auto").strip().lower()
    if ln not in valid_lanes:
        ln = "auto"
    hex_col = str(color or "#5cc8ff").strip().lower()
    if not re.fullmatch(r"#[0-9a-f]{6}", hex_col):
        hex_col = "#5cc8ff"

    store = _load(data_dir)
    if len(store["agents"]) >= _MAX_CUSTOM:
        raise ValueError(f"Custom agent limit reached ({_MAX_CUSTOM}). Remove one first.")

    base_id = _slug(clean_name)
    existing_ids = {a.get("id") for a in store["agents"]}
    aid = base_id if base_id not in existing_ids else f"{base_id}-{uuid.uuid4().hex[:4]}"

    item = {
        "id": aid,
        "name": clean_name,
        "department": dept,
        "department_id": dept,
        "role": re.sub(r"\s+", " ", str(role or "Custom Specialist")).strip()[:36],
        "mission": clean_mission,
        "lane": ln,
        "approval": "policy" if ln == "escalate" else ("approval_to_send" if ln == "approval" else "auto"),
        "color": hex_col,
        "rgb": _rgb_for_hex(hex_col),
        "cues": _extract_cues(clean_name, clean_mission, cues),
        "enabled": True,
        "protected": False,
        "custom": True,
        "tools": list(tools), "playbook_id": template, "memory_domain": role_template.memory_domain,
        "show_orb": bool(show_orb),
        "created_at": _now_iso(),
    }
    store["agents"].append(item)
    _save(store, data_dir)
    return item


def toggle_custom_agent(agent_id: str, enabled: bool, *, data_dir: Path | None = None) -> dict:
    aid = str(agent_id or "").strip().lower()
    store = _load(data_dir)
    for a in store["agents"]:
        if a.get("id") == aid:
            a["enabled"] = bool(enabled)
            _save(store, data_dir)
            return dict(a)
    raise ValueError(f"Custom agent '{aid}' not found.")


def delete_custom_agent(agent_id: str, *, data_dir: Path | None = None) -> dict:
    aid = str(agent_id or "").strip().lower()
    store = _load(data_dir)
    idx = next((i for i, a in enumerate(store["agents"]) if a.get("id") == aid), -1)
    if idx < 0:
        raise ValueError(f"Custom agent '{aid}' not found.")
    removed = store["agents"].pop(idx)
    _save(store, data_dir)
    return removed


def restore_custom_agent(agent_data: dict, *, data_dir: Path | None = None) -> dict:
    if not isinstance(agent_data, dict) or not agent_data.get("name"):
        raise ValueError("Invalid custom agent record.")
    store = _load(data_dir)
    aid = str(agent_data.get("id") or _slug(str(agent_data["name"])))
    if any(a.get("id") == aid for a in store["agents"]):
        return next(a for a in store["agents"] if a.get("id") == aid)
    rec = {**agent_data, "id": aid, "custom": True}
    store["agents"].append(rec)
    _save(store, data_dir)
    return rec


def overview(*, data_dir: Path | None = None) -> dict:
    return {
        "ok": True,
        "custom_agents": list_custom_agents(data_dir=data_dir),
        "templates": AGENT_TEMPLATES,
        "colors": list(COLOR_PALETTE.keys()),
    }
