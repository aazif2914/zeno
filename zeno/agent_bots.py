"""Per-agent deployable sub-bots (local JSON store + real LLM execution).

Specialists own saved, on-demand worker prompts for research, drafting and
analysis. A run uses the router and optional Second Brain context to generate
output for review. Side effects are reviewed through the existing approval inbox.
"""
from __future__ import annotations

import datetime
import json
import re
import uuid
from functools import wraps
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import RLock
from typing import Callable

from . import config as _cfg
from .agents import AGENT_BY_ID, agent_lane

_STORE_FILE = "agent_bots.json"
_MAX_BOTS = 60
_store_lock = RLock()
_active_runs: dict[tuple[Path, str], str] = {}


def _edit_store(edit):
    @wraps(edit)
    def locked(*args, **kwargs):
        with _store_lock:
            data_dir = _store_path(kwargs.get("data_dir")).parent.resolve()
            return edit(*args, **{**kwargs, "data_dir": data_dir})
    return locked

BOT_PRESETS: dict[str, list[dict[str, str]]] = {
    "marketer": [
        {"name": "Hook & Ad Copy Bot", "task_prompt": "Generate 5 scroll-stopping hooks and 2 concise ad angles grounded in our offer and audience. Never invent fake stats."},
        {"name": "Reel Strategist Bot", "task_prompt": "Outline 3 short-form Instagram/YouTube Shorts scripts with hook, value beat, and natural CTA."},
    ],
    "trader": [
        {"name": "Paper Risk Checker", "task_prompt": "Review trade setup assumptions, max loss per trade, R:R ratio, and position sizing discipline. Paper analysis only — never place real orders."},
        {"name": "Premarket Brief Bot", "task_prompt": "List the top 3 risk checks, key macro themes to watch, and invalidation rules before entering any position today."},
    ],
    "researcher": [
        {"name": "Competitor Scout Bot", "task_prompt": "Identify key positioning gaps, pricing tiers, and messaging angles to verify against competitors in our niche."},
        {"name": "Market Digest Bot", "task_prompt": "Summarize the highest-leverage trends and practical takeaways we should act on this week."},
    ],
    "sales": [
        {"name": "Lead Follow-Up Bot", "task_prompt": "Draft a warm, non-pushy follow-up message that re-opens the conversation and asks one clear qualifying question. Never commit unauthorized prices."},
        {"name": "Objection Handler Bot", "task_prompt": "Draft calm, experienced responses to common buyer objections (price, timing, trust) while protecting margin and brand credibility."},
    ],
    "operator": [
        {"name": "Morning Ops Bot", "task_prompt": "Create a crisp morning priority checklist separating urgent decisions, quick wins, and deep work blocks."},
        {"name": "Order Delay Watcher", "task_prompt": "Draft proactive, reassuring delay-update templates and an escalation checklist for late orders."},
    ],
    "creator": [
        {"name": "Script Writer Bot", "task_prompt": "Write one tight, conversational video or thread script ready for Boss review."},
        {"name": "Listing Optimizer Bot", "task_prompt": "Improve product headline, bullet benefits, and trust proof without hype or fabricated claims."},
    ],
    "architect": [
        {"name": "Spec Checker Bot", "task_prompt": "Break down the feature goal into clean modules, failure modes, edge cases, and a tight test plan."},
    ],
    "builder": [
        {"name": "Test Plan Bot", "task_prompt": "List the highest-risk unit and integration tests needed before shipping the current change."},
    ],
    "memory": [
        {"name": "Knowledge Tidy Bot", "task_prompt": "Propose clean tags and takeaways for organizing our latest business notes and lessons."},
    ],
    "critic": [
        {"name": "Assumption Auditor Bot", "task_prompt": "Stress-test our latest plan like a skeptical customer. List the top 3 flaws and how to fix each."},
    ],
    "evolver": [
        {"name": "Workflow Upgrade Bot", "task_prompt": "Suggest 2 practical automations or process tweaks to save time this week. Proposals only."},
    ],
    "guardian": [
        {"name": "Safety Gate Bot", "task_prompt": "Audit pending plans for privacy leaks, unauthorized pricing/refund commitments, or risky auto-actions."},
    ],
    "school": [
        {"name": "Parent Note Bot", "task_prompt": "Draft a calm, warm, clear parent update with dates, times, and next steps ready for review."},
        {"name": "Lesson Prep Bot", "task_prompt": "Build a clean lesson outline with learning goal, engaging hook, practice activity, and quick check."},
    ],
}


LOCAL_MISSIONS = {"Create Inbox task":"task", "Create Google task":"google",
                  "Save engagement report":"report","Retry app checks":"retry",
                  "Create customer draft":"draft", "Hold matching order":"hold"}
for _aid, _missions in {
    "operator": ("Create Inbox task","Create Google task"),
    "sales": ("Create Inbox task","Create customer draft","Hold matching order"),
    "marketer": ("Save engagement report",),
    "guardian": ("Retry app checks",),
}.items():
    BOT_PRESETS[_aid].extend({"name": mission + " · approval", "task_prompt":mission} for mission in _missions)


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
        return {"bots": [], "updated_at": ""}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict) and isinstance(raw.get("bots"), list):
            return {"bots": raw["bots"][-_MAX_BOTS:], "starter_state": raw.get("starter_state", {}), "updated_at": str(raw.get("updated_at") or "")}
    except Exception:
        pass
    return {"bots": [], "updated_at": ""}


def _save(store: dict, data_dir: Path | None = None) -> None:
    path = _store_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"bots": list(store.get("bots") or [])[-_MAX_BOTS:], "updated_at": _now_iso()}
    if store.get("starter_state"):
        payload["starter_state"] = store["starter_state"]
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


def list_bots(agent_id: str | None = None, *, data_dir: Path | None = None) -> list[dict]:
    bots = _load(data_dir)["bots"]
    if agent_id:
        aid = agent_id.strip().lower()
        return [b for b in bots if b.get("agent_id") == aid]
    return list(bots)


_STATE_FIELDS = ("tools_used","evidence","playbook_id","blocked","approval_id","status", "runs_count", "last_output", "last_error", "last_run_at")


def _starters(store, data_dir):
    """On-demand definitions outside the saved bot quota. No writes on read."""
    from .custom_agents import list_custom_agents

    definitions = {aid: presets[0] for aid, presets in BOT_PRESETS.items() if presets}
    for agent in list_custom_agents(data_dir=data_dir):
        definitions[agent["id"]] = {
            "name": agent["name"] + " Brief",
            "task_prompt": "Draft a brief for your assigned mission. Identify missing inputs and propose next steps for review.",
        }
    saved = {(b.get("agent_id"), b.get("task_prompt")) for b in store["bots"]}
    workers = []
    for aid, definition in definitions.items():
        bid = "starter-" + aid
        state = store.get("starter_state", {}).get(bid, {})
        if not state and (aid, definition["task_prompt"]) in saved:
            continue
        worker = {"id": bid, "agent_id": aid, **definition, "starter": True,
                  "status": "idle", "runs_count": 0, "last_output": "", "last_error": ""}
        worker.update({key: state[key] for key in _STATE_FIELDS if key in state})
        if worker["status"] == "running" and (_store_path(data_dir).resolve(), bid) not in _active_runs:
            worker["status"] = "interrupted"
        workers.append(worker)
    return workers


def _workers(store, bid, data_dir):
    return _starters(store, data_dir) if bid.startswith("starter-") else store["bots"]


def _save_worker(store, worker, data_dir):
    if worker.get("starter"):
        store.setdefault("starter_state", {})[worker["id"]] = {
            key: worker[key] for key in _STATE_FIELDS if key in worker
        }
    _save(store, data_dir)


def bots_summary(*, data_dir: Path | None = None) -> dict:
    store = _load(data_dir)
    bots = store["bots"]
    by_agent: dict[str, int] = {}
    counts = dict.fromkeys(("running","idle","done","stopped","failed","waiting_approval","partial","denied","queued"),0)
    for b in bots:
        aid = str(b.get("agent_id") or "")
        by_agent[aid] = by_agent.get(aid, 0) + 1
        st = str(b.get("status") or "idle")
        if st in counts:
            counts[st] += 1
    return {
        "ok": True,
        "total": len(bots),
        **counts,
        "by_agent": by_agent,
        "bots": list(reversed(bots)),
        "presets": BOT_PRESETS,
        "starters": _starters(store, data_dir),
    }


def _resolve_agent(agent_id: str, *, data_dir: Path | None = None) -> dict | None:
    aid = str(agent_id or "").strip().lower()
    if aid in AGENT_BY_ID:
        a = AGENT_BY_ID[aid]
        return {"id": a.id, "name": a.name, "department": a.department, "mission": a.mission, "lane": agent_lane(a)}
    try:
        from .custom_agents import get_custom_agent

        ca = get_custom_agent(aid, data_dir=data_dir)
        if ca:
            return {"id": ca["id"], "name": ca["name"], "department": ca.get("department", "research"), "mission": ca.get("mission", ""), "lane": ca.get("lane", "auto")}
    except Exception:
        pass
    return None


@_edit_store
def deploy_bot(
    agent_id: str,
    name: str,
    task_prompt: str,
    *,
    role: str = "worker_bot",
    source: str = "manual",
    data_dir: Path | None = None,
) -> dict:
    aid = str(agent_id or "").strip().lower()
    parent = _resolve_agent(aid, data_dir=data_dir)
    if parent is None:
        raise ValueError(f"Unknown parent agent '{aid}'.")
    clean_name = re.sub(r"\s+", " ", str(name or "")).strip()[:64]
    clean_task = str(task_prompt or "").strip()[:1000]
    if not clean_name:
        raise ValueError("Give the bot a short name.")
    if not clean_task:
        raise ValueError("Describe what this bot should do.")
    store = _load(data_dir)
    if len(store["bots"]) >= _MAX_BOTS:
        raise ValueError(f"Bot limit reached ({_MAX_BOTS}). Remove an old bot first.")
    bot = {
        "id": "bot-" + uuid.uuid4().hex[:8],
        "agent_id": aid,
        "agent_name": parent["name"],
        "department": parent["department"],
        "lane": parent["lane"],
        "name": clean_name,
        "role": str(role or "worker_bot").strip()[:40],
        "task_prompt": clean_task,
        "status": "idle",
        "source": str(source or "manual")[:24],
        "runs_count": 0,
        "last_output": "",
        "last_error": "",
        "created_at": _now_iso(),
        "last_run_at": "",
    }
    store["bots"].append(bot)
    _save(store, data_dir)
    return bot


@_edit_store
def restore_bot(bot_data: dict, *, data_dir: Path | None = None) -> dict:
    """Re-insert a recently deleted bot (supports Undo snackbar)."""
    if not isinstance(bot_data, dict) or _resolve_agent(str(bot_data.get("agent_id") or ""), data_dir=data_dir) is None:
        raise ValueError("Invalid bot record to restore.")
    store = _load(data_dir)
    bid = str(bot_data.get("id") or ("bot-" + uuid.uuid4().hex[:8]))
    if any(b.get("id") == bid for b in store["bots"]):
        return next(b for b in store["bots"] if b.get("id") == bid)
    if bid.startswith("starter-") or bot_data.get("starter") or len(store["bots"]) >= _MAX_BOTS:
        raise ValueError("Cannot restore this bot. Check the bot limit and ID.")
    restored = {**bot_data, "id": bid}
    if restored.get("status") == "running":
        restored["status"] = "idle"
    store["bots"].append(restored)
    _save(store, data_dir)
    return restored


@_edit_store
def toggle_bot(bot_id: str, enabled: bool | None = None, *, data_dir: Path | None = None) -> dict:
    bid = str(bot_id or "").strip()
    store = _load(data_dir)
    for b in _workers(store, bid, data_dir):
        if b.get("id") == bid:
            want_on = (b.get("status") == "stopped") if enabled is None else bool(enabled)
            active = (_store_path(data_dir), bid) in _active_runs
            b["status"] = ("running" if active else "idle") if want_on else "stopped"
            _save_worker(store, b, data_dir)
            return dict(b)
    raise ValueError(f"Bot '{bid}' not found.")


@_edit_store
def delete_bot(bot_id: str, *, data_dir: Path | None = None) -> dict:
    bid = str(bot_id or "").strip()
    store = _load(data_dir)
    idx = next((i for i, b in enumerate(store["bots"]) if b.get("id") == bid), -1)
    if idx < 0:
        raise ValueError(f"Bot '{bid}' not found.")
    removed = store["bots"].pop(idx)
    _save(store, data_dir)
    _active_runs.pop((_store_path(data_dir), bid), None)
    return removed


def verify_worker(directory, bid, agent_id):
    with _store_lock:
        worker = next((b for b in _workers(_load(directory), bid, directory) if b["id"] == bid), None)
        if not worker or worker["agent_id"] != agent_id or worker["status"] == "stopped":
            raise ValueError("Worker is paused, removed or reassigned.")


def finish_approval(directory, approval_id, status, output):
    """Reflect a committed decision in all workers waiting for this exact receipt."""
    from .agent_runtime import _clean
    with _store_lock:
        directory = directory.resolve()
        store = _load(directory)
        changed = False
        for worker in [*store["bots"], *store.get("starter_state", {}).values()]:
            if worker.get("approval_id") != approval_id:
                continue
            if worker["status"] != "stopped":
                worker["status"] = status
            worker["last_output"] = _clean(str(output))[:2000]
            worker["last_error"] = worker["last_output"] if status in ("failed", "partial", "denied") else ""
            changed = True
        if changed:
            _save(store, directory)


def run_bot(
    bot_id: str,
    extra_input: str = "",
    *,
    second_brain=None,
    brain=None,
    llm_fn: Callable[[str, str], str] | None = None,
    data_dir: Path | None = None,
) -> dict:
    """Execute one bot's real scoped task via the configured LLM."""
    from .grounding import compose_grounded_reply
    from .private_text import mask_secrets

    bid = str(bot_id or "").strip()
    data_dir = _store_path(data_dir).parent.resolve()
    run_key = (_store_path(data_dir), bid)
    run_id = uuid.uuid4().hex
    with _store_lock:
        store = _load(data_dir)
        bot = next((b for b in _workers(store, bid, data_dir) if b.get("id") == bid), None)
        if bot is None:
            raise ValueError(f"Bot '{bid}' not found.")
        from .agents import is_agent_enabled
        from .custom_agents import get_custom_agent

        aid = bot["agent_id"]
        enabled = (is_agent_enabled(aid, data_dir=data_dir) if aid in AGENT_BY_ID else
                   (get_custom_agent(aid, data_dir=data_dir) or {}).get("enabled", False))
        if not enabled:
            raise ValueError("Enable the parent specialist before running this bot.")
        if bot.get("status") == "stopped":
            raise ValueError(f"Bot '{bot.get('name')}' is paused. Resume it before running.")
        if run_key in _active_runs:
            raise ValueError(f"Bot '{bot.get('name')}' is already running.")
        if bot["status"] == "waiting_approval":
            return {"ok": True, "bot": dict(bot)}
        bot["status"] = "running"
        _save_worker(store, bot, data_dir)
        _active_runs[run_key] = run_id

    parent = _resolve_agent(bot["agent_id"], data_dir=data_dir)
    parent_name = parent["name"] if parent else bot["agent_id"]
    parent_mission = parent["mission"] if parent else ""

    sources: list[dict] = []
    from .agent_runtime import run_agent_with_tools, _clean
    res = {}
    system = (
        f"You are '{bot['name']}', a specialized worker bot deployed under ZenO's {parent_name} agent "
        f"(reporting through ZenO to the Boss). {parent_mission} "
        "Execute the task directly with concrete, honest, ready-to-use output. "
        "Never send external messages, place real trades, promise discounts/refunds, or invent private facts. "
        "Write cleanly for the Boss — no robotic filler, no bracket citation tags."
    )
    prompt = f"BOT MISSION:\n{bot['task_prompt']}\n"
    if extra_input.strip():
        prompt += f"\nBOSS FOCUS / INPUT:\n{extra_input.strip()[:1200]}\n"
    prompt += "\nDeliver crisp, actionable output ready for the Boss to review."

    error = ""
    output = ""
    try:
        mission = bot["task_prompt"].strip().casefold()
        local_actions = {name.casefold():op for name,op in LOCAL_MISSIONS.items()}
        if mission in local_actions:
            from .agent_assignments import propose
            if brain is None or brain.memory.db_path.parent.resolve() != data_dir:
                raise ValueError("Select the same workspace as the Inbox.")
            receipt = propose(brain.memory, aid, local_actions[mission], bot_id=bid)
            raw = str(receipt)
            res = dict(status=receipt.status,approval_id=receipt.approval_id,
                       tools_used=["local_app_review"],playbook_id=aid)
        elif mission == "review app alerts":
            from .agent_runtime import local_app_report
            res = local_app_report(aid, brain, data_dir)
            raw = res["content"]
            sources.extend(res["evidence"])
        elif llm_fn is not None:
            raw = str(llm_fn(_clean(prompt), _clean(system)) or "").strip()
        else:
            res = run_agent_with_tools(aid, prompt, system=system, brain=brain,
                                       second_brain=second_brain, purpose="heavy", data_dir=data_dir,
                                       bot_id=bid)
            sources.extend(res["evidence"])
            if res["status"] in ("failed","blocked"):
                raise ValueError(res["content"])
            raw = str((res or {}).get("content") or "").strip()
        if not raw:
            raise RuntimeError("The model returned an empty reply.")
        output = raw if res.get("status") == "waiting_approval" else compose_grounded_reply(raw, sources, audience="owner", channel="text")[:4000]
    except Exception as exc:
        error = mask_secrets(str(exc) or type(exc).__name__)[:300]

    with _store_lock:
        if _active_runs.get(run_key) != run_id:
            return {"ok": False, "error": "The bot was removed during the run."}
        try:
            store = _load(data_dir)
            current = next((row for row in _workers(store, bid, data_dir) if row.get("id") == bid), None)
            if current is None:
                return {"ok": False, "error": "The bot was removed during the run."}
            if current["status"] != "stopped":
                current["status"] = "failed" if error else res.get("status","done")
            for field in ("tools_used","evidence","playbook_id","approval_id","blocked"):
                current[field] = res.get(field, [] if field not in ("playbook_id","approval_id") else "")
            current["last_error"] = error
            current["last_run_at"] = _now_iso()
            if not error:
                current["last_output"] = output
                current["runs_count"] = int(current.get("runs_count") or 0) + 1
            _save_worker(store, current, data_dir)
            response = {"ok": False, "error": error, "bot": dict(current)} if error else {"ok": True, "bot": dict(current)}
        finally:
            _active_runs.pop(run_key, None)
    # Approval can arrive between the SQLite insert and saving the bot file.
    # Read SQLite outside the bot lock to preserve the memory -> bot lock order.
    if res.get("approval_id") and brain is not None:
        row = brain.memory.approval_result(res["approval_id"])
        if row:
            finish_approval(data_dir,res["approval_id"],row["status"],row["output"])
            response["bot"].update(status=row["status"],last_output=_clean(row["output"]))
    return response
