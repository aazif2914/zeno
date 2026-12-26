"""Multi-perspective Council: real parallel member agents + moderator.

v2 replaces the single-call simulation: Operator/Growth/Risk members answer
in parallel (each failure-tolerant), then a moderator synthesizes the final
four-section reply. If every member fails, council falls back to the legacy
single-call prompt. `run_group_council` runs the same deliberation over a
group's agent members and posts the exchange into the group log.
"""
from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor

from .grounding import sources_block
from .providers.base import ProviderError
from .providers.router import call_brain

# role -> (title, lens, registry agent whose mission grounds the role)
_ROLES = (
    ("operator", "Operator", "execution, cost, and time", "operator"),
    ("growth", "Growth", "upside, demand, and audience", "marketer"),
    ("risk", "Risk", "downside, failure modes, and guardrails", "guardian"),
)

_MEMBER_TIMEOUT_S = 90
_GROUP_PARALLEL = 4


def _ask(fn, prompt: str, system: str, model: str = "") -> str:
    if model:
        try:
            res = fn(prompt, system=system, purpose="chat", model=model)
        except TypeError:
            res = fn(prompt, system=system, purpose="chat")
    else:
        res = fn(prompt, system=system, purpose="chat")
    return str((res or {}).get("content") or "").strip()


_VOTE_RE = re.compile(r"VOTE:\s*(yes|no|abstain)", re.IGNORECASE)


def _parse_vote(text: str) -> str:
    found = _VOTE_RE.findall(text or "")
    return found[-1].lower() if found else "abstain"


def _tally(votes: dict) -> dict:
    tally = {"yes": 0, "no": 0, "abstain": 0}
    for vote in votes.values():
        tally[vote] = tally.get(vote, 0) + 1
    return tally


def _run_parallel(tasks, fn):
    """tasks: list[(key, prompt, system[, model])] -> {key: (ok, text)}."""
    results = {}
    if not tasks:
        return results
    norm = [(t[0], t[1], t[2], t[3] if len(t) > 3 else "") for t in tasks]
    pool = ThreadPoolExecutor(max_workers=min(_GROUP_PARALLEL, len(norm)))
    try:
        futures = {key: pool.submit(_ask, fn, prompt, system, model)
                   for key, prompt, system, model in norm}
        for key, prompt, system, model in norm:
            try:
                text = futures[key].result(timeout=_MEMBER_TIMEOUT_S)
                results[key] = (bool(text), text)
            except Exception:
                results[key] = (False, "")
    finally:
        # Don't let a hung member block the council past its own timeout.
        pool.shutdown(wait=False, cancel_futures=True)
    return results


def _sources(second_brain, q, preferred_domains):
    if second_brain is None:
        return []
    try:
        return second_brain.context_for(q, preferred_domains=preferred_domains, limit=4)
    except Exception:
        return []


def _member_prompt(title, lens, q, src_text):
    return (
        f"TOPIC: {q}\n\n"
        + (f"SAVED KNOWLEDGE (cite [S#] when relevant):\n{src_text}\n\n" if src_text else "")
        + f"You are the {title} member of a Zeno council, judging through the {lens} lens. "
        "Reply in 1-2 sentences only, from your lens. "
        "End with ' VOTE: yes' if you favor acting on the topic, ' VOTE: no' if "
        "against, or ' VOTE: abstain'. "
        "Never invent private stats or promise guaranteed returns."
    )


def _member_system(title, agent_id):
    mission = ""
    try:
        from .agents import AGENT_BY_ID
        agent = AGENT_BY_ID.get(agent_id)
        if agent:
            mission = f" Your registry mission: {agent.mission}"
    except Exception:
        pass
    return (f"You are Zeno's {title} council member.{mission} Be practical, candid, "
            "concise, and grounded strictly in provided sources when personal facts "
            "are mentioned.")


def _legacy_prompt(q, src_text):
    return (
        f"TOPIC: {q}\n\n"
        + (f"SAVED KNOWLEDGE (cite [S#] when relevant):\n{src_text}\n\n" if src_text else "")
        + "Respond concisely with exactly these four short sections:\n"
        "1. Operator (execution, cost, time): 1-2 sentences.\n"
        "2. Growth (upside, demand, audience): 1-2 sentences.\n"
        "3. Risk (downside, failure modes, guardrails): 1-2 sentences.\n"
        "4. Recommendation: 1 crisp next move.\n"
        "Never invent private stats or promise guaranteed returns."
    )


_LEGACY_SYSTEM = (
    "You are Zeno running a compact three-angle council review. Be practical, "
    "candid, concise, and grounded strictly in provided sources when personal facts are mentioned."
)


def _assemble_fallback(member_texts: dict, titles: dict) -> str:
    lines = []
    for i, (key, title) in enumerate(titles.items(), 1):
        if member_texts.get(key):
            lines.append(f"{i}. {title}: {member_texts[key]}")
    lines.append("4. Recommendation: Council moderator was unavailable; "
                 "weigh the member views above before acting.")
    return "\n".join(lines)


def run_council(
    topic: str,
    *,
    second_brain=None,
    preferred_domains: tuple[str, ...] | list[str] = (),
    answer_fn=None,
) -> dict:
    """Run Operator/Growth/Risk in parallel, then moderate into one reply."""
    q = (topic or "").strip()
    if not q:
        return {"ok": False, "detail": "Give me a decision or topic, e.g. `council raise prices by 20%`."}
    sources = _sources(second_brain, q, preferred_domains)
    src_text = sources_block(sources)
    fn = answer_fn or call_brain

    tasks = [(role, _member_prompt(title, lens, q, src_text), _member_system(title, agent_id))
             for role, title, lens, agent_id in _ROLES]
    results = _run_parallel(tasks, fn)
    members = [{"role": role, "ok": ok, "reply": text[:2000],
                "vote": _parse_vote(text) if ok else "abstain"}
               for role, _t, _l, _a in _ROLES
               for ok, text in [results.get(role, (False, ""))]]
    votes = {m["role"]: m["vote"] for m in members}
    tally = _tally(votes)
    member_texts = {role: results[role][1] for role, *_ in _ROLES if results.get(role, (False, ""))[0]}

    if not member_texts:
        # Every member failed: legacy single-call fallback.
        try:
            content = _ask(fn, _legacy_prompt(q, src_text), _LEGACY_SYSTEM)
        except ProviderError as exc:
            return {"ok": False, "detail": f"AI route unavailable for council review: {exc}",
                    "members": members, "mode": "single"}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "detail": f"Council review failed: {str(exc)[:180]}",
                    "members": members, "mode": "single"}
        if not content:
            return {"ok": False, "detail": "Council returned an empty reply.",
                    "members": members, "mode": "single"}
        return {"ok": True, "topic": q, "sources": len(sources), "reply": content,
                "members": members, "mode": "single"}

    views = "\n\n".join(f"{title.upper()}: {member_texts[role]}"
                        for role, title, _l, _a in _ROLES if role in member_texts)
    mod_prompt = (
        f"TOPIC: {q}\n\n"
        + (f"SAVED KNOWLEDGE (cite [S#] when relevant):\n{src_text}\n\n" if src_text else "")
        + f"COUNCIL MEMBER VIEWS:\n{views}\n\n"
        + f"MEMBER VOTES: yes={tally['yes']} no={tally['no']} abstain={tally['abstain']}\n\n"
        "Synthesize into exactly these four short sections:\n"
        "1. Operator (execution, cost, time): 1-2 sentences.\n"
        "2. Growth (upside, demand, audience): 1-2 sentences.\n"
        "3. Risk (downside, failure modes, guardrails): 1-2 sentences.\n"
        "4. Recommendation: 1 crisp next move.\n"
        "Ground every claim in the member views or saved knowledge."
    )
    mod_system = (
        "You are Zeno moderating a council review for your owner. Be warm, candid, decisive, "
        "and clear on trade-offs; synthesize strictly from member views without inventing facts."
    )
    try:
        content = _ask(fn, mod_prompt, mod_system)
    except Exception:
        content = ""
    if not content:
        titles = {role: title for role, title, _l, _a in _ROLES}
        content = _assemble_fallback(member_texts, titles)
        mode = "parallel-fallback"
    else:
        mode = "parallel"
    return {"ok": True, "topic": q, "sources": len(sources), "reply": content,
            "members": members, "mode": mode, "votes": votes, "tally": tally}


def run_group_council(
    store,
    group_id: str,
    topic: str,
    *,
    second_brain=None,
    preferred_domains: tuple[str, ...] | list[str] = (),
    answer_fn=None,
) -> dict:
    """Deliberate with a group's agent members and post into its log.

    Raises KeyError for an unknown group (store contract). Successful member
    replies are posted as agent messages; the moderated synthesis is posted
    as the critic agent when it is a member, else as a system message.
    """
    q = (topic or "").strip()
    if not q:
        return {"ok": False, "detail": "Give the council a topic to deliberate on."}
    group = store.get(group_id)
    from .agents import AGENT_BY_ID

    agent_ids = [m["ref_id"] for m in group["members"] if m["kind"] == "agent"]
    if not agent_ids:
        return {"ok": False, "detail": "This group has no agent members to deliberate."}
    sources = _sources(second_brain, q, preferred_domains)
    src_text = sources_block(sources)
    fn = answer_fn or call_brain

    member_models = {m["ref_id"]: str(m.get("model") or "")
                     for m in group["members"] if m["kind"] == "agent"}
    tasks = []
    for agent_id in agent_ids:
        agent = AGENT_BY_ID.get(agent_id)
        name, mission = (agent.name, agent.mission) if agent else (agent_id, "")
        prompt = (
            f"TOPIC: {q}\n\n"
            + (f"SAVED KNOWLEDGE (cite [S#] when relevant):\n{src_text}\n\n" if src_text else "")
            + f"You are {name} in a Zeno group council. {mission} "
            "Reply in 1-3 sentences from your specialty. "
            "End with ' VOTE: yes' if you favor acting, ' VOTE: no' if against, "
            "or ' VOTE: abstain'."
        )
        system = (f"You are Zeno's {name}. Be practical, candid, and concise; "
                  "ground personal facts strictly in the provided sources.")
        tasks.append((agent_id, prompt, system, member_models.get(agent_id, "")))

    results = _run_parallel(tasks, fn)
    members = []
    for agent_id in agent_ids:
        ok, text = results.get(agent_id, (False, ""))
        members.append({"agent_id": agent_id, "ok": ok, "reply": text[:2000],
                        "vote": _parse_vote(text) if ok else "abstain"})
        if ok and text:
            store.post_message(group_id, "agent", agent_id, text)
    votes = {m["agent_id"]: m["vote"] for m in members}
    tally = _tally(votes)

    member_texts = {aid: results[aid][1] for aid in agent_ids if results.get(aid, (False, ""))[0]}
    if not member_texts:
        return {"ok": False, "detail": "Every council member failed to answer.",
                "members": members, "mode": "group"}

    views = "\n\n".join(f"{AGENT_BY_ID[aid].name.upper() if aid in AGENT_BY_ID else aid.upper()}: {text}"
                        for aid, text in member_texts.items())
    mod_prompt = (
        f"TOPIC: {q}\n\n"
        + (f"SAVED KNOWLEDGE (cite [S#] when relevant):\n{src_text}\n\n" if src_text else "")
        + f"COUNCIL MEMBER VIEWS:\n{views}\n\n"
        + f"MEMBER VOTES: yes={tally['yes']} no={tally['no']} abstain={tally['abstain']}\n\n"
        "Synthesize the council into: areas of agreement, disagreements, "
        "and one crisp recommendation. Be concise and grounded."
    )
    try:
        content = _ask(fn, mod_prompt,
                       "You are Zeno moderating a group council. Synthesize only "
                       "what the members said; do not invent facts.")
    except Exception:
        content = ""
    if not content:
        content = "Council synthesis:\n" + views
    poster_kind, poster_id = ("agent", "critic") if "critic" in agent_ids else ("system", "council")
    store.post_message(group_id, poster_kind, poster_id, content[:4000])
    return {"ok": True, "topic": q, "sources": len(sources), "reply": content,
            "members": members, "mode": "group", "group_id": group["id"],
            "votes": votes, "tally": tally}
