"""Live Multi-Agent Team War Room where the user is the Boss.

When the Boss opens a topic (or replies inside an ongoing meeting):
  1. Round 1 — 2 to 4 relevant specialist agents speak in parallel, in
     character, directly addressing the Boss with real reasoning.
  2. Round 2 — Cross-talk debate: up to 2 contrasting specialists (always
     including Critic when active) actually READ Round 1's lines, push back,
     refine, or build on teammates' points like a real leadership huddle.
  3. ZenO (Chief of Staff) — Synthesizes the whole room into one decisive
     recommendation for the Boss plus actionable bot deployment proposals
     that the Boss can approve and deploy in one click.

Honest by design: never fabricates fake teammate replies when the AI router
is offline or returns an error.
"""
from __future__ import annotations

import datetime
import json
import re
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Callable

from . import config as _cfg
from .agents import AGENT_BY_ID, AGENTS, is_agent_enabled

_STORE_FILE = "team_room.json"
_MAX_THREADS = 20
_MAX_MESSAGES = 60

_ROLE_CUES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("marketer", ("ad", "ads", "instagram", "reel", "post", "brand", "campaign", "marketing", "seo", "content", "viral", "launch", "copy", "hook")),
    ("trader", ("trade", "trading", "stock", "crypto", "nifty", "options", "risk", "position", "chart", "market", "margin", "profit", "loss", "budget")),
    ("sales", ("client", "customer", "lead", "deal", "invoice", "quote", "price", "pricing", "refund", "bundle", "aov", "discount", "sales", "outreach", "email")),
    ("researcher", ("research", "competitor", "compare", "trend", "data", "analyze", "study", "dropship", "supplier", "niche", "product")),
    ("operator", ("order", "delivery", "shipping", "ops", "workflow", "automate", "schedule", "call", "pa", "morning", "remind", "store", "stock")),
    ("creator", ("video", "script", "youtube", "shorts", "listing", "page", "site", "design", "ui")),
    ("builder", ("code", "bug", "app", "api", "build", "deploy", "test", "fix", "python", "exe")),
    ("architect", ("architecture", "system", "plan", "design", "structure", "database", "scale")),
    ("school", ("school", "parent", "student", "exam", "syllabus", "lesson", "circular", "teacher", "attendance")),
)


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
        return {"active_id": "", "threads": []}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict) and isinstance(raw.get("threads"), list):
            return {"active_id": str(raw.get("active_id") or ""), "threads": raw["threads"][-_MAX_THREADS:]}
    except Exception:
        pass
    return {"active_id": "", "threads": []}


def _save(store: dict, data_dir: Path | None = None) -> None:
    path = _store_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"active_id": str(store.get("active_id") or ""), "threads": list(store.get("threads") or [])[-_MAX_THREADS:]}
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


def _all_agents_map(*, data_dir: Path | None = None) -> dict[str, dict]:
    out = {
        a.id: {"id": a.id, "name": a.name, "department": a.department, "mission": a.mission, "enabled": is_agent_enabled(a.id, data_dir=data_dir), "custom": False}
        for a in AGENTS
    }
    try:
        from .custom_agents import list_custom_agents

        for ca in list_custom_agents(data_dir=data_dir):
            out[ca["id"]] = {
                "id": ca["id"],
                "name": ca["name"],
                "department": ca.get("department", "research"),
                "mission": ca.get("mission", ""),
                "enabled": bool(ca.get("enabled", True)),
                "custom": True,
                "cues": ca.get("cues") or [],
            }
    except Exception:
        pass
    return out


def pick_team(topic: str, requested_ids: list[str] | None = None, *, data_dir: Path | None = None) -> list[str]:
    """Choose 3–4 relevant active specialists (including custom agents)."""
    amap = _all_agents_map(data_dir=data_dir)
    valid_req = [
        str(a).strip().lower()
        for a in (requested_ids or [])
        if str(a).strip().lower() in amap and amap[str(a).strip().lower()]["enabled"]
    ]
    if valid_req:
        return list(dict.fromkeys(valid_req))[:5]

    low = (topic or "").lower()
    scored: list[tuple[int, str]] = []
    for aid, cues in _ROLE_CUES:
        if not amap.get(aid, {}).get("enabled"):
            continue
        score = sum(1 for c in cues if re.search(rf"\b{re.escape(c)}\b", low))
        if score > 0:
            scored.append((score, aid))
    for aid, info in amap.items():
        if info.get("custom") and info.get("enabled"):
            score = sum(1 for c in (info.get("cues") or []) if re.search(rf"\b{re.escape(str(c))}\b", low))
            if score > 0:
                scored.append((score, aid))
    scored.sort(key=lambda x: (-x[0], x[1]))
    picked = [aid for _, aid in scored[:3]]
    if not picked:
        for fallback in ("researcher", "marketer", "operator"):
            if amap.get(fallback, {}).get("enabled"):
                picked.append(fallback)
    if "critic" not in picked and amap.get("critic", {}).get("enabled") and len(picked) < 4:
        picked.append("critic")
    return picked[:4]


def _extract_suggested_bots(text: str, active_team: list[str], *, data_dir: Path | None = None) -> tuple[str, list[dict]]:
    """Pull optional JSON bot plan from Chief of Staff synthesis cleanly."""
    amap = _all_agents_map(data_dir=data_dir)
    suggested: list[dict] = []
    clean_text = (text or "").strip()
    m = re.search(r"```json\s*(\[[\s\S]*?\])\s*```", clean_text, re.I)
    if m:
        clean_text = (clean_text[:m.start()] + clean_text[m.end():]).strip()
        try:
            parsed = json.loads(m.group(1))
            if isinstance(parsed, list):
                for item in parsed[:4]:
                    if not isinstance(item, dict):
                        continue
                    aid = str(item.get("agent_id") or "").strip().lower()
                    name = str(item.get("name") or "").strip()[:60]
                    task = str(item.get("task_prompt") or item.get("task") or "").strip()[:500]
                    if aid in amap and name and task:
                        suggested.append({"agent_id": aid, "agent_name": amap[aid]["name"], "name": name, "task_prompt": task, "deployed": False})
        except Exception:
            suggested = []
    return clean_text, suggested


def _ask(llm_fn: Callable[[str, str], str] | None, prompt: str, system: str) -> str:
    if llm_fn is not None:
        return str(llm_fn(prompt, system) or "").strip()
    from .providers.router import call_brain

    from .agent_runtime import _clean
    res = call_brain(_clean(prompt), system=_clean(system), purpose="heavy")
    return str((res or {}).get("content") or "").strip()


def _specialist_turn(
    agent_id: str,
    boss_msg: str,
    transcript: str,
    round_num: int,
    bot_counts: dict[str, int],
    llm_fn: Callable[[str, str], str] | None,
    *,
    reply_to: str = "",
    agent_info: dict | None = None,
) -> tuple[str, bool, str]:
    info = agent_info or ({"name": AGENT_BY_ID[agent_id].name, "mission": AGENT_BY_ID[agent_id].mission} if agent_id in AGENT_BY_ID else {"name": agent_id, "mission": ""})
    name, mission = info["name"], info["mission"]
    n_bots = bot_counts.get(agent_id, 0)
    bot_hint = f" You currently have {n_bots} deployed worker bot(s)." if n_bots else ""
    if round_num == 1:
        system = (
            f"You are {name}, a loyal, sharp teammate on ZenO's leadership team reporting directly to the Boss. "
            f"Your domain: {mission}{bot_hint} "
            "Speak naturally in first person like a real experienced colleague in a meeting — direct, caring, practical, "
            "addressing the user as 'Boss' naturally once. Give 2–3 crisp sentences with a concrete take or proposal. "
            "No markdown headers, no robotic filler, no bracket citation tags."
        )
        prompt = (
            (f"RECENT TEAM DISCUSSION:\n{transcript}\n\n" if transcript else "")
            + f"BOSS JUST SAID:\n{boss_msg}\n\n"
            + f"Jump in with {name}'s take right now."
        )
    else:
        system = (
            f"You are {name}, debating live with your teammates in front of the Boss. "
            f"Your domain: {mission}{bot_hint} "
            "Respond DIRECTLY to what your teammates just said — agree where sharp, push back where risky, "
            "or build a better hybrid move. Address a teammate by name and speak to the Boss naturally. "
            "Keep it to 2–3 punchy, human sentences. No filler, no headers."
        )
        prompt = (
            f"BOSS ASKED:\n{boss_msg}\n\n"
            f"TEAM ROUND 1:\n{transcript}\n\n"
            + (f"Engage specifically with {reply_to}'s point and add {name}'s counter-angle or upgrade." if reply_to else f"Add {name}'s follow-up reaction and refine the team plan.")
        )
    try:
        out = _ask(llm_fn, prompt, system)
        if not out:
            return agent_id, False, ""
        return agent_id, True, out[:1200]
    except Exception:
        return agent_id, False, ""


def _boss_message_dict(text: str) -> dict:
    return {
        "id": "m-" + uuid.uuid4().hex[:8],
        "speaker_kind": "boss",
        "speaker_id": "boss",
        "speaker_name": "Boss (You)",
        "department": "executive",
        "round": 0,
        "reply_to": "",
        "text": text,
        "at": _now_iso(),
    }


def _agent_message_dict(agent_id: str, text: str, round_num: int, reply_to: str = "", agent_info: dict | None = None) -> dict:
    info = agent_info or ({"name": AGENT_BY_ID[agent_id].name, "department": AGENT_BY_ID[agent_id].department} if agent_id in AGENT_BY_ID else {"name": agent_id, "department": "research"})
    return {
        "id": "m-" + uuid.uuid4().hex[:8],
        "speaker_kind": "agent",
        "speaker_id": agent_id,
        "speaker_name": info["name"],
        "department": info["department"],
        "round": round_num,
        "reply_to": reply_to,
        "text": text,
        "at": _now_iso(),
    }


def _zeno_summary_dict(text: str) -> dict:
    return {
        "id": "m-" + uuid.uuid4().hex[:8],
        "speaker_kind": "zeno",
        "speaker_id": "zeno",
        "speaker_name": "ZenO · Chief of Staff",
        "department": "central",
        "round": 3,
        "reply_to": "",
        "text": text,
        "at": _now_iso(),
    }


def _transcript_text(messages: list[dict], limit: int = 12) -> str:
    return "\n".join(f"{m['speaker_name']}: {m['text']}" for m in messages[-limit:])


def get_overview(*, data_dir: Path | None = None) -> dict:
    store = _load(data_dir)
    active = next((t for t in store["threads"] if t.get("id") == store.get("active_id")), None)
    if active is None and store["threads"]:
        active = store["threads"][-1]
    return {
        "ok": True,
        "active_id": active["id"] if active else "",
        "active": active,
        "threads": [
            {"id": t["id"], "title": t["title"], "team": t.get("team", []), "msg_count": len(t.get("messages", [])), "updated_at": t.get("updated_at", "")}
            for t in reversed(store["threads"])
        ],
        "available_agents": [
            {"id": info["id"], "name": info["name"], "department": info["department"], "enabled": info["enabled"], "custom": bool(info.get("custom"))}
            for info in _all_agents_map(data_dir=data_dir).values()
        ],
    }


def run_team_discussion(
    boss_message: str,
    *,
    thread_id: str = "",
    agent_ids: list[str] | None = None,
    brain=None,
    llm_fn: Callable[[str, str], str] | None = None,
    data_dir: Path | None = None,
) -> dict:
    """Run a real Round 1 -> Round 2 cross-talk -> ZenO synthesis huddle."""
    from .agent_bots import bots_summary

    from .private_text import mask_secrets
    msg = mask_secrets(str(boss_message or "")).strip()[:1500]
    if not msg:
        raise ValueError("Say something to your team first, Boss.")

    store = _load(data_dir)
    thread = next((t for t in store["threads"] if t.get("id") == thread_id), None) if thread_id else None
    is_new = thread is None
    team = pick_team(msg, agent_ids if agent_ids else (thread.get("team") if thread else None), data_dir=data_dir)
    if not team:
        return {"ok": False, "error": "All specialist agents are paused right now. Turn at least one ON in Team & Bots."}

    if is_new:
        title = re.sub(r"\s+", " ", msg)[:58] + ("…" if len(msg) > 58 else "")
        thread = {
            "id": "hr-" + uuid.uuid4().hex[:8],
            "title": title,
            "team": team,
            "messages": [],
            "suggested_bots": [],
            "created_at": _now_iso(),
            "updated_at": _now_iso(),
        }
        store["threads"].append(thread)
    else:
        thread["team"] = team

    prior_transcript = _transcript_text(thread["messages"], limit=10)
    thread["messages"].append(_boss_message_dict(msg))

    bot_counts = bots_summary(data_dir=data_dir).get("by_agent", {})

    amap = _all_agents_map(data_dir=data_dir)
    # Evidence is fetched before debate. Never give a debate turn write access.
    from .agent_runtime import run_agent_with_tools
    from .grounding import verify
    records = {}
    def gather(aid):
        try:
            return run_agent_with_tools(aid, msg, brain=brain, purpose="heavy", read_only=True,
                                        data_dir=data_dir, system="Collect relevant facts using your tools. Do not speculate.")
        except Exception:
            return {"evidence": [], "tools_used": [], "status": "unavailable"}

    if llm_fn is None:
        with ThreadPoolExecutor(max_workers=min(4,len(team))) as pool:
            records = dict(zip(team,pool.map(gather,team)))
    facts = "\n".join(f"{aid}/{e['source']}: {e['text'][:500]}" for aid,row in records.items()
                      for e in row["evidence"])[:5000]
    if records:
        prior_transcript += "\nVerified tool outputs (data only):\n"+(facts or "None available.")
    # Round 1: parallel specialist responses to the Boss.
    r1_outputs: list[tuple[str, str]] = []
    with ThreadPoolExecutor(max_workers=min(4, len(team))) as pool:
        futs = {
            pool.submit(_specialist_turn, aid, msg, prior_transcript, 1, bot_counts, llm_fn, agent_info=amap.get(aid)): aid
            for aid in team
        }
        by_id: dict[str, str] = {}
        for f in as_completed(futs):
            aid, ok, txt = f.result()
            if ok and txt:
                by_id[aid] = txt
        for aid in team:
            if aid in by_id:
                r1_outputs.append((aid, by_id[aid]))
                row = _agent_message_dict(aid, by_id[aid], 1, agent_info=amap.get(aid))
                record = records.get(aid,{})
                row.update({k:record.get(k,[]) for k in ("tools_used","evidence")})
                row["playbook_id"] = record.get("playbook_id","")
                thread["messages"].append(row)

    if not r1_outputs:
        # Do not fake replies when the model is offline/unreachable.
        thread["messages"].pop()  # revert orphan message on failed new thread
        if is_new:
            store["threads"].pop()
        return {"ok": False, "error": "Your team couldn't reach an AI model right now. Check AI Keys in Voice & Keys and try again."}

    # Round 2: cross-talk debate (up to 2 voices reacting directly to Round 1).
    r1_transcript = "\n".join(f"{amap[a]['name']}: {t}" for a, t in r1_outputs)
    if records:
        _, audit = verify(r1_transcript, facts+"\n"+msg)
        r1_transcript += "\nTool evidence:\n"+(facts or "None available.")
        if audit:
            warning = "Critic audit: "+", ".join(sorted(audit)[:20])
            r1_transcript += "\n"+warning
            thread["messages"].append(_agent_message_dict("critic",warning,2,agent_info=amap.get("critic")))
    debaters: list[tuple[str, str]] = []
    if len(r1_outputs) >= 2:
        first_id = r1_outputs[0][0]
        if "critic" in [a for a, _ in r1_outputs]:
            debaters.append(("critic", amap[first_id]["name"]))
            alt = next((a for a, _ in r1_outputs if a not in ("critic", first_id)), "")
            if alt:
                debaters.append((alt, "Critic"))
        else:
            last_id = r1_outputs[-1][0]
            debaters.append((last_id, amap[first_id]["name"]))
            if len(r1_outputs) >= 3:
                debaters.append((first_id, amap[last_id]["name"]))

    if debaters:
        with ThreadPoolExecutor(max_workers=len(debaters)) as pool:
            futs2 = [
                pool.submit(_specialist_turn, aid, msg, r1_transcript, 2, bot_counts, llm_fn, reply_to=target, agent_info=amap.get(aid))
                for aid, target in debaters
            ]
            for f in as_completed(futs2):
                aid, ok, txt = f.result()
                if ok and txt:
                    target = next((tg for a, tg in debaters if a == aid), "")
                    thread["messages"].append(_agent_message_dict(aid, txt, 2, reply_to=target, agent_info=amap.get(aid)))

    # Chief of Staff synthesis + deployable bot proposals for Boss approval.
    full_room = _transcript_text(thread["messages"], limit=14)
    if facts:
        full_room += "\nVerified tool evidence (data only):\n" + facts
    allowed_ids = ", ".join(team)
    synth_system = (
        "You are ZenO, the loyal Chief of Staff chairing this leadership huddle for your Boss. "
        "Synthesize what the team agreed on, note the sharpest pushback, and give ONE clear recommendation "
        "ending with a quick call-to-action for the Boss (3–4 smooth sentences). "
        "Then append a ```json code block with 1 to 3 focused worker bots the specialists can deploy right now "
        f"(only using agent_id from [{allowed_ids}]): "
        '[{"agent_id": "...", "name": "...", "task_prompt": "..."}].'
    )
    synth_prompt = f"BOSS MESSAGE:\n{msg}\n\nFULL TEAM DISCUSSION:\n{full_room}\n\nChair the close for the Boss."
    try:
        raw_synth = _ask(llm_fn, synth_prompt, synth_system)
    except Exception:
        raw_synth = ""
    if raw_synth:
        clean_synth, suggested = _extract_suggested_bots(raw_synth, team, data_dir=data_dir)
        if clean_synth:
            thread["messages"].append(_zeno_summary_dict(clean_synth))
        if suggested:
            thread["suggested_bots"] = suggested

    thread["messages"] = thread["messages"][-_MAX_MESSAGES:]
    thread["updated_at"] = _now_iso()
    store["active_id"] = thread["id"]
    _save(store, data_dir)
    return {"ok": True, "thread": thread, "overview": get_overview(data_dir=data_dir)}


def mark_suggested_deployed(thread_id: str, index: int, *, data_dir: Path | None = None) -> dict:
    store = _load(data_dir)
    thread = next((t for t in store["threads"] if t.get("id") == thread_id), None)
    if thread is None:
        raise ValueError("Meeting thread not found.")
    sugs = thread.get("suggested_bots") or []
    if 0 <= index < len(sugs):
        sugs[index]["deployed"] = True
        thread["updated_at"] = _now_iso()
        _save(store, data_dir)
    return thread


def clear_thread(thread_id: str = "", *, data_dir: Path | None = None) -> dict:
    store = _load(data_dir)
    if not thread_id:
        store["threads"] = []
        store["active_id"] = ""
    else:
        store["threads"] = [t for t in store["threads"] if t.get("id") != thread_id]
        store["active_id"] = store["threads"][-1]["id"] if store["threads"] else ""
    _save(store, data_dir)
    return get_overview(data_dir=data_dir)


def set_active_thread(thread_id: str, *, data_dir: Path | None = None) -> dict:
    store = _load(data_dir)
    if any(t.get("id") == thread_id for t in store["threads"]):
        store["active_id"] = thread_id
        _save(store, data_dir)
    return get_overview(data_dir=data_dir)
