"""Master orchestrator: one objective -> assigned agent tasks -> reviewed run.

Objectives run as background jobs (max two at a time) with per-task status
persisted in SQLite, so the Workflows view can show live progress and the
run survives a UI refresh. Planning is deterministic keyword routing by
default, with an optional validated LLM planner (`planner: "llm"`).

Execution reuses the Brain's existing commands and approval executor.
Publish/send/build/deploy steps follow the autonomy policy in
config/config.json (`autonomy`): "auto" executes through the normal
approved path immediately, "approval" waits in the queue. Trader work is
live-data backed; real-money orders go through broker.py when configured
and fall back to the paper simulator otherwise. After execution the Critic
verifies numbers (and optionally reviews semantically), the Evolver stores
proposals and — when build autonomy allows — queues them as dev tasks.
"""
from __future__ import annotations

import json
import re
import threading
import time

from .agents import AGENTS, AGENT_BY_ID, DEPARTMENTS, agents_by_department
from .actions import ActionResult, action_result
from .config import autonomy_allows, load_settings
from .grounding import verify

MAX_TASKS = 12
_JOB_SEMAPHORE = threading.BoundedSemaphore(2)
_APPROVAL_ACTION = {
    "post_social": "publish", "publish_product": "publish",
    "send_message": "send", "dev_task": "build", "store_write": "deploy",
}
_NO_UPGRADES = "No upgrades proposed: objective completed within policy; keep current agent routing."


def _subject(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").replace("|", "-")).strip()[:90] or "the objective"


def _keyword_plan(objective: str) -> list[dict]:
    text = (objective or "").strip()
    low = text.lower()
    subject = _subject(text)
    numbers = re.findall(r"\d+(?:\.\d+)?", text)
    urls = re.findall(r"https?://\S+", text)
    tasks: list[dict] = []
    seen: set[tuple[str, str, str]] = set()

    def add(agent_id, title, command=None, kind="auto", approval_kind=None, payload=None):
        key = (agent_id, title, kind)
        if key in seen:
            return
        seen.add(key)
        tasks.append({
            "agent_id": agent_id, "title": title, "command": command,
            "kind": kind, "approval_kind": approval_kind, "payload": payload or {},
        })

    def has(*phrases):
        return any(p in low for p in phrases)

    add("memory", "Recall sourced context", f"memory about {subject}")

    if has("research", "look up", "internet", "web"):
        add("researcher", "Live web research", f"research {subject}")
    elif has("competitor", "market", "trend", "scout", "rival", "opportunit"):
        add("researcher", "Scout sourced evidence", f"scout {subject}")
    if has("trad", "stock", "crypto", "portfolio", "invest", "quote", "backtest"):
        add("trader", "Review paper portfolio (simulation only)", "paper portfolio")

    software = has("build", "code", "bug", "fix", "deploy", "software", "tool")
    if software or has("website", "landing page", "web page"):
        add("architect", "Summarise codebase and plan the build", "code summary .")
    if has("website", "landing page", "web page", "site"):
        add("creator", "Forge draft site page", f"site forge {subject}")
    if software:
        add("builder", "Dev task via OpenCode", None, kind="approval",
            approval_kind="dev_task", payload={"prompt": text[:500], "cwd": "."})

    if has("video", "reel", "content", "script", "promo"):
        add("creator", "Create promo reel draft", f"promo reel {subject}")
    if "listing" in low:
        add("creator", "Draft grounded listing", f"draft listing {subject}")

    if has("store", "order", "business", "brief", "morning", "daily ops"):
        add("operator", "Morning briefing", "briefing")
        add("operator", "Store pulse", "store status")
    if has("supplier", "lead", "client", "customer"):
        add("sales", "Supplier vault review", "supplier list")
    if has("grow", "growth", "audience", "follower", "campaign", "traffic", "ads", "ad plan"):
        if len(numbers) >= 2:
            cmd = f"ad plan {numbers[0]} {numbers[1]}" + (f" {numbers[2]}" if len(numbers) > 2 else "")
        else:
            cmd = "intel"
        add("marketer", "Campaign / growth plan", cmd)

    if has("publish") and has("instagram", "post", "social", "reel"):
        add("creator", "Publish post", None, kind="approval",
            approval_kind="post_social",
            payload={"caption": text[:300], "image_url": urls[0] if urls else "", "video_url": ""})
    elif has("publish", "push live", "list product", "put online"):
        add("creator", "Publish listing", None, kind="approval",
            approval_kind="publish_product",
            payload={"name": subject, "title": subject, "description": text[:500],
                     "regular_price": numbers[0] if numbers else ""})
    if has("send", "email", "whatsapp", "telegram", "outreach"):
        channel = "email" if "email" in low else "whatsapp" if "whatsapp" in low else "telegram"
        payload = {"channel": channel, "text": text[:300]}
        if channel == "email":
            payload.update({"to": "", "subject": subject, "body": text[:500]})
        add("sales", "Send outreach/message", None, kind="approval",
            approval_kind="send_message", payload=payload)

    add("guardian", "Policy check on approvals and limits", "approvals", kind="internal")
    add("critic", "Review outputs and verify numbers", None, kind="internal")
    add("evolver", "Propose improvements from findings", None, kind="internal")
    return tasks[:MAX_TASKS]


def _llm_plan(brain, objective: str) -> list[dict] | None:
    """Optional LLM plan, strictly validated against the registry allowlist."""
    try:
        from .agent_runtime import run_agent_with_tools

        roster = "\n".join(
            f"- {a.id} ({a.name}): {a.mission} Commands: {', '.join(a.commands) or '(internal)'}"
            for a in AGENTS)
        prompt = (
            "Plan this objective as JSON only: a list of tasks "
            '{"agent_id": "...", "title": "...", "command": "...", "kind": "auto"|"approval"|"internal", '
            '"approval_kind": "", "payload": {}}. Use only these agents:\n'
            f"{roster}\nObjective: {objective}\n"
            "Commands must start with one of that agent's listed commands. "
            "Publish/send/dev tasks must use kind=approval with approval_kind one of "
            "post_social, publish_product, send_message, dev_task. Max 9 tasks.")
        res = run_agent_with_tools("architect", prompt, brain=brain, allow_tools=False,
                                   system="You output only valid JSON.", purpose="heavy")
        raw = res.get("content") or ""
        m = re.search(r"\[.*\]", raw, re.S)
        if not m:
            return None
        data = json.loads(m.group(0))
        if not isinstance(data, list):
            return None
        tasks: list[dict] = []
        for item in data[:9]:
            if not isinstance(item, dict):
                return None
            agent = AGENT_BY_ID.get(str(item.get("agent_id") or ""))
            if agent is None:
                return None
            kind = str(item.get("kind") or "auto")
            if kind not in ("auto", "approval", "internal"):
                return None
            command = str(item.get("command") or "")
            if kind == "auto" and not any(command == prefix or command.startswith(prefix + " ")
                                          for prefix in agent.commands):
                return None
            approval_kind = str(item.get("approval_kind") or "")
            if kind == "approval" and approval_kind not in _APPROVAL_ACTION:
                return None
            tasks.append({
                "agent_id": agent.id, "title": str(item.get("title") or agent.name)[:80],
                "command": command or None, "kind": kind,
                "approval_kind": approval_kind or None,
                "payload": item.get("payload") if isinstance(item.get("payload"), dict) else {},
            })
        if not tasks:
            return None
        # Memory first, central staff last — same shape as the keyword plan.
        tasks = [t for t in tasks if t["agent_id"] != "memory"]
        tasks.insert(0, {"agent_id": "memory", "title": "Recall sourced context",
                         "command": f"memory about {_subject(objective)}", "kind": "auto",
                         "approval_kind": None, "payload": {}})
        for aid, title in (("guardian", "Policy check on approvals and limits"),
                           ("critic", "Review outputs and verify numbers"),
                           ("evolver", "Propose improvements from findings")):
            if not any(t["agent_id"] == aid for t in tasks):
                tasks.append({"agent_id": aid, "title": title, "command": None,
                              "kind": "internal", "approval_kind": None, "payload": {}})
        return tasks[:MAX_TASKS]
    except Exception:
        return None


def build_plan(objective: str, brain=None) -> list[dict]:
    mode = str(load_settings().get("planner") or "auto").lower()
    use_llm = mode == "llm"
    if mode == "auto" and brain is not None:
        try:
            from .config import resolve_key
            from .providers.router import DIRECT_ORDER

            use_llm = any(resolve_key(name) for name in DIRECT_ORDER)
        except Exception:
            use_llm = False
    if brain is not None and use_llm:
        planned = _llm_plan(brain, objective)
        if planned:
            return planned
    return _keyword_plan(objective)


def _run_critic(memory, objective: str, results: list[dict], brain=None) -> dict:
    done = sum(1 for r in results if r["status"] == "done")
    failed = sum(1 for r in results if r["status"] in ("failed", "partial", "denied"))
    queued = sum(1 for r in results if r["status"] == "waiting_approval")
    sources = [objective] + [str(f.get("text") or "") for f in memory.recall(objective, limit=10)]
    combined = "\n".join(r.get("output") or "" for r in results)
    ok, problems = verify(combined, "\n".join(sources))
    score = round(10 * done / max(1, done + failed)) if (done + failed) else 0
    if problems:
        score = max(0, score - 2)
    if brain is not None and load_settings().get("critic_llm"):
        try:
            from .agent_runtime import run_agent_with_tools

            res = run_agent_with_tools("critic", brain=brain, purpose="heavy",
                allow_tools=False, sources=combined, prompt=
                f"Score this objective run 0-10 for groundedness and completeness. "
                f"Reply with only the integer.\nObjective: {objective[:200]}\nOutputs:\n{combined[:1500]}",
                system="You are a strict reviewer. Reply with only an integer 0-10.")
            m = re.search(r"\b([0-9]|10)\b", res.get("content") or "")
            if m:
                score = int(m.group(1))
                if problems:
                    score = max(0, score - 2)
        except Exception:
            pass
    memory.audit("critic", "review", f"score {score}/10 · unverified numbers: {len(problems)}")
    return {"score": score, "problems": problems, "done": done, "failed": failed, "queued": queued}


def _run_evolver(memory, objective: str, results: list[dict], critic: dict) -> list[str]:
    proposals: list[str] = []
    for r in results:
        if r["status"] == "failed":
            name = AGENT_BY_ID[r["agent_id"]].name
            proposals.append(f"Add a fallback or retry for {name} task '{r['title']}' after its failure "
                             f"in objective '{objective[:60]}'.")
    if critic["queued"]:
        proposals.append(f"Review the {critic['queued']} queued approval(s) from this objective and "
                         "tighten the publish/send/deploy checklist before the next run.")
    if critic["problems"]:
        proposals.append("Require sourced numbers before reporting Trader/Marketer figures "
                         "(critic found unverified numbers).")
    if not proposals:
        proposals.append(_NO_UPGRADES)
    for proposal in proposals:
        memory.remember(proposal, source="evolver", topic="improvement")
        memory.audit("evolver", "proposal", proposal[:200])
    return proposals


def _format_report(objective, plan, results, critic=None, proposals=None, guardian=None, dry=False):
    lines = [f"Objective: {objective}"]
    if dry:
        lines.append(f"\nPlan ({len(plan)} tasks) — dry run, nothing executed:")
        for t in plan:
            agent = AGENT_BY_ID[t["agent_id"]]
            route = (f"auto: {t['command']}" if t["kind"] == "auto"
                     else f"approval ({t['approval_kind']})" if t["kind"] == "approval"
                     else "internal review")
            lines.append(f"• [{agent.department}] {agent.name}: {t['title']} — {route}")
        lines.append("\nRun it for real with `objective <goal>` (same text).")
        return "\n".join(lines)
    lines.append("\nSummary:")
    done_items = [r for r in results if r["status"] == "done" and str(r.get("output") or "").strip()]
    lines.append(f"• {sum(1 for r in results if r['status'] == 'done')} completed, "
                 f"{sum(1 for r in results if r['status'] == 'partial')} partial, "
                 f"{sum(1 for r in results if r['status'] == 'waiting_approval')} waiting approval, "
                 f"{sum(1 for r in results if r['status'] == 'failed')} failed, "
                 f"{sum(1 for r in results if r['status'] == 'denied')} denied, "
                 f"{sum(1 for r in results if r['status'] == 'blocked')} blocked.")
    for item in done_items[:3]:
        first_line = str(item["output"]).splitlines()[0][:180]
        lines.append(f"• {AGENT_BY_ID[item['agent_id']].name}: {first_line}")
    lines.append("\nRun results:")
    by_key = {(r["agent_id"], r["title"]): r for r in results}
    for t in plan:
        agent = AGENT_BY_ID[t["agent_id"]]
        r = by_key.get((t["agent_id"], t["title"]))
        if t["kind"] == "internal":
            lines.append(f"• [{agent.department}] {agent.name}: {t['title']} — internal step done")
        elif r is None:
            lines.append(f"• [{agent.department}] {agent.name}: {t['title']} — skipped")
        else:
            mark = {"done": "✓", "waiting_approval": "•", "failed": "✗", "partial": "•", "denied": "✗", "running": "•"}.get(r["status"], "•")
            lines.append(f"{mark} [{agent.department}] {agent.name}: {t['title']} — {r['status']}")
            if r["status"] == "waiting_approval":
                lines.append(f"    Approval #{r.get('approval_id')} queued in Approvals.")
            elif r.get("output"):
                lines.append("    " + str(r["output"])[:320])
    if critic is not None:
        lines.append(f"\nCritic: {critic['score']}/10"
                     + (f" · unverified numbers: {', '.join(critic['problems'][:4])}" if critic["problems"] else " · numbers sourced"))
    if proposals:
        lines.append("Evolver proposals:")
        lines += [f"• {p}" for p in proposals]
    if guardian is not None:
        lines.append(f"Guardian: approvals pending {guardian['before']} → {guardian['after']} this run. "
                     "Steps follow your autonomy policy (auto runs when connected; approval waits). "
                     "Trader uses live data, broker execution only when configured.")
    return "\n".join(lines)


def _execute_plan(brain, text: str, plan: list[dict], objective_id: int | None = None,
                  task_ids: dict | None = None, prior=()) -> str:
    memory = brain.memory
    pending_before = len(memory.pending_approvals())
    memory.audit("guardian", "check", f"pending approvals before objective: {pending_before}")
    results: list[dict] = list(prior)
    prior_outputs = [f"[{r['agent_id']}] {r['title']}: {r['output'][:400]}" for r in prior]
    blocked_by = ""

    def _task_row(task, status, output="", approval_id=0):
        if objective_id and task_ids:
            tid = task_ids.get(id(task))
            if tid:
                memory.update_objective_task(tid, status, output, approval_id)

    for task in plan:
        if task["kind"] == "internal":
            continue
        if not blocked_by and memory.automation_paused() is True:
            blocked_by = "automation was paused"
        if blocked_by:
            note = f"Stopped after {blocked_by}. Review the earlier step before starting this one."
            _task_row(task, "blocked", note)
            results.append({**task, "status": "blocked", "output": note, "approval_id": 0})
            continue
        agent = AGENT_BY_ID[task["agent_id"]]
        _task_row(task, "running")
        if task["kind"] == "approval":
            payload = dict(task.get("payload") or {})
            if prior_outputs and "context" not in payload:
                payload["context"] = "\n".join(prior_outputs[-4:])[:1800]
            ok_now, aid = memory.request_action(
                task["approval_kind"],
                f"[{agent.name}] {task['title']} — objective: {text[:140]}",
                json.dumps(payload))
            _task_row(task, "waiting_approval", f"Approval #{aid} waiting.", aid)
            action = _APPROVAL_ACTION.get(task["approval_kind"])
            outcome = brain._exec_if_auto(action, aid) if action and autonomy_allows(action) else None
            if outcome is None:
                outcome = ActionResult(f"Approval #{aid} waiting.", "waiting_approval", aid)
            else:
                outcome = action_result(outcome)
        else:
            try:
                cmd = task["command"] or ""
                if prior_outputs and cmd.startswith(("draft listing ", "promo reel ", "site forge ")):
                    memory.remember(f"Workflow context for {text[:60]}: " + " | ".join(prior_outputs[-2:])[:600],
                                    source="orchestrator", topic="workflow-context")
                outcome = action_result(brain.handle(cmd))
            except Exception as error:
                outcome = ActionResult(f"Failed: {str(error)[:250]}", "failed")

        memory.audit(agent.id, "run" if outcome.status == "done" else
                     "queued" if outcome.status == "waiting_approval" else outcome.status, task["title"])
        _task_row(task, outcome.status, outcome, outcome.approval_id)
        if outcome.status == "done" and str(outcome).strip():
            prior_outputs.append(f"[{agent.name}] {task['title']}: {str(outcome)[:400]}")
        results.append({**task, "status": outcome.status, "output": str(outcome),
                        "approval_id": outcome.approval_id})
        if outcome.status != "done":
            blocked_by = task["title"]

    critic = _run_critic(memory, text, results, brain=brain)
    proposals = _run_evolver(memory, text, results, critic)

    guardian = {"before": pending_before, "after": len(memory.pending_approvals())}
    memory.audit("guardian", "check", f"pending approvals after objective: {guardian['after']}")
    memory.remember(
        f"Objective '{text[:140]}' — {critic['done']} done, {critic['queued']} queued for approval, "
        f"{critic['failed']} failed. Critic score {critic['score']}/10.",
        source="orchestrator", topic="objective")
    lesson = (f"Reflection on '{text[:80]}': score {critic['score']}/10, "
              f"{critic['failed']} failed, {critic['queued']} queued"
              + (f"; unverified numbers: {', '.join(critic['problems'][:3])}" if critic["problems"] else "")
              + ". Reuse what worked; fix failures before repeating this objective type.")
    memory.remember(lesson, source="reflection", topic="reflection")
    memory.audit("critic", "reflection", lesson[:200])
    return _format_report(text, plan, results, critic, proposals, guardian)


def run_objective(brain, objective: str, execute: bool = True) -> str:
    memory = brain.memory
    text = (objective or "").strip()
    if not text:
        return "Give me an objective, Boss — e.g. `objective research competitors and draft a listing for Widget`."
    memory.audit("orchestrator", "objective_received", text[:200])
    if not execute:
        return _format_report(text, build_plan(text), [], dry=True)
    return _execute_plan(brain, text, build_plan(text, brain=brain))


def start_objective(brain, objective: str) -> int:
    """Queue an objective as a background job; returns its objective id."""
    memory = brain.memory
    text = (objective or "").strip()
    oid = memory.create_objective(text)
    memory.audit("orchestrator", "objective_received", text[:200])
    def _job():
        with _JOB_SEMAPHORE:
            memory.update_objective(oid, "running")
            try:
                plan = build_plan(text, brain=brain)
                task_ids = memory.save_objective_plan(oid,plan)
                report = _execute_plan(brain, text, plan, objective_id=oid, task_ids=task_ids)
                memory.refresh_objective(oid, report)
            except Exception as error:
                memory.update_objective(oid, "failed", f"Objective failed: {error}"[:500])
                memory.audit("orchestrator", "objective_failed", str(error)[:200])

    threading.Thread(target=_job, daemon=True, name=f"zeno-objective-{oid}").start()
    return oid


def continue_objective(brain, oid):
    from .mail_conversation import result
    memory = brain.memory
    if memory.automation_paused():
        return result("Resume automation first.", "clarify", operation="workflow.resume")
    if not _JOB_SEMAPHORE.acquire(blocking=False):
        return result("Workflows are busy. Try again shortly.", "clarify", operation="workflow.resume")
    try:
        claim = memory.claim_remaining_plan(oid)
        if not claim:
            return result("No safe continuation. Review pending, failed or uncertain steps in Workflows.",
                          "clarify", operation="workflow.resume")
        text, prior, plan = claim
        try:
            report = _execute_plan(brain,text,plan,oid,{id(t):t["id"] for t in plan},prior)
            memory.refresh_objective(oid,report)
        except Exception:
            memory.update_objective(oid,"failed","Stopped. Check the last step before starting again.")
    finally:
        _JOB_SEMAPHORE.release()
    obj = memory.get_objective(oid)
    answer = result(objective_status_text(memory,oid),obj["status"],operation="workflow.resume")
    answer.approval_id = next((t["approval_id"] for t in obj["tasks"]
                               if t["status"]=="waiting_approval"),0)
    return answer


def objective_status_text(memory, objective_id: int | None = None) -> str:
    obj = memory.get_objective(objective_id) if objective_id else None
    if obj is None:
        rows = memory.list_objectives(limit=5)
        if not rows:
            return "No objectives yet, Boss. Start one with `objective <goal>`."
        obj = rows[0]
    lines = [f"Objective #{obj['id']} [{obj['status']}]: {obj['objective']}"]
    for t in obj.get("tasks") or memory.list_objective_tasks(obj["id"]):
        agent = AGENT_BY_ID.get(t["agent_id"])
        name = agent.name if agent else t["agent_id"]
        if t["kind"] != "internal":
            lines.append(f"• {name}: {t['title']} — {t['status']}")
            if t.get("output"):
                lines.append("  " + t["output"][:320])

    if any(t["status"]=="blocked" for t in obj.get("tasks",[])):
        lines.append(f"After earlier steps succeed, say “continue workflow {obj['id']}”.")
    return "\n".join(lines)


def agent_status(memory) -> dict:
    """Real per-agent status from audit rows + persisted objective jobs."""
    rows = memory.recent_audit(limit=500)
    stats: dict[str, dict] = {}
    for agent in AGENTS:
        mine = [r for r in rows if r.get("actor") == agent.id]
        runs = sum(1 for r in mine if r.get("action") in ("run", "done") or str(r.get("action", "")).startswith("cmd:"))
        queued = sum(1 for r in mine if r.get("action") == "queued")
        failed = sum(1 for r in mine if r.get("action") == "failed")
        if mine and mine[0].get("action") == "queued":
            status = "queued"
        elif mine and mine[0].get("action") == "failed":
            status = "attention"
        elif runs:
            status = "active"
        else:
            status = "idle"
        stats[agent.id] = {
            "id": agent.id, "name": agent.name, "mission": agent.mission,
            "department": agent.department, "status": status,
            "runs": runs, "queued": queued, "failed": failed,
            "last_run": mine[0]["created_at"] if mine else None,
        }
    departments = [{
        "id": d.id, "number": d.number, "name": d.name, "tagline": d.tagline,
        "agents": [stats[a.id] for a in agents_by_department(d.id)],
    } for d in DEPARTMENTS]
    objectives = [{
        "id": o["id"], "objective": o["objective"], "status": o["status"],
        "at": o["created_at"], "tasks": o.get("tasks") or [],
        "report": o["report"] if o["status"] == "interrupted" else "",
    } for o in memory.list_objectives(limit=5)]
    if not objectives:
        objectives = [{"id": None, "objective": r.get("detail") or "", "status": "unverified",
                       "at": r.get("created_at"), "tasks": []}
                      for r in rows if r.get("actor") == "orchestrator"
                      and r.get("action") == "objective_received"][:5]
    return {"departments": departments, "recent_objectives": objectives,
            "pending_approvals": len(memory.pending_approvals())}


def agents_status_text(memory) -> str:
    status = agent_status(memory)
    lines = ["Workflow roles — twelve specialists across six departments, with shared review:"]
    for dept in status["departments"]:
        lines.append(f"\n{dept['number']} {dept['name']} — {dept['tagline']}")
        for a in dept["agents"]:
            if a["runs"] or a["queued"] or a["failed"]:
                when = time.strftime("%d %b %H:%M", time.localtime(a["last_run"])) if a["last_run"] else "?"
                detail = f"{a['status']} · {a['runs']} run(s), {a['queued']} queued, {a['failed']} failed · last {when}"
            else:
                detail = "idle · no runs yet"
            lines.append(f"• {a['name']}: {detail}")
    lines.append("\nGive me one objective with `objective <goal>` and I'll plan, assign, execute and review it.")
    return "\n".join(lines)
