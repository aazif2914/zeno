"""ZenO Flow Engine — lightweight local Trigger -> Steps -> Action runner.

Pure Python, zero Docker/Node overhead, stored per profile inside
``profile_data_dir() / "flows.json"``. Supports:
  - ``command``: run any ZenO command (respects agent ON/OFF & escalation)
  - ``http_request``: GET/POST JSON to any public webhook/API (SSRF-guarded, retries)
  - ``email``: send via SMTP (approval-gated)
  - ``if_contains``: conditional stop/continue gate
  - ``note``: record a message or summary

Variable substitution supports ``{{input}}``, ``{{last_output}}``, and
``{{step_1}}``, ``{{step_2}}``, ... across steps.
"""
from __future__ import annotations

import datetime
import json
import re
import time
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Callable

import requests

from . import config as _cfg
from .actions import action_result
from .security_shield import is_safe_public_url

_FLOWS_FILE = "flows.json"
_MAX_FLOWS = 50
_MAX_STEPS = 12
_MAX_RUNS = 30
_ALLOWED_STEP_TYPES = ("command", "http_request", "email", "if_contains", "note")
_EXTERNAL_TYPES = frozenset({"http_request", "email"})
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")
_VAR_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_]+)\s*\}\}")

STARTER_TEMPLATES: tuple[dict, ...] = (
    {
        "id": "morning-ops-check",
        "name": "Morning Ops Check",
        "trigger": "manual",
        "steps": [
            {"type": "command", "command": "night prep"},
            {"type": "command", "command": "followup"},
            {"type": "note", "text": "Morning check completed: {{last_output}}"},
        ],
    },
    {
        "id": "overdue-followup-alert",
        "name": "Overdue Follow-up Alert",
        "trigger": "manual",
        "steps": [
            {"type": "command", "command": "followup"},
            {"type": "if_contains", "needle": "overdue", "case_sensitive": False},
            {"type": "note", "text": "Action needed — overdue deals found:\n{{step_1}}"},
        ],
    },
    {
        "id": "site-seo-audit",
        "name": "Site Stack & SEO Audit",
        "trigger": "manual",
        "steps": [
            {"type": "command", "command": "inspect site {{input}}"},
            {"type": "note", "text": "Audit complete for {{input}}."},
        ],
    },
    {
        "id": "weekly-founder-loop",
        "name": "Weekly Founder Growth Loop",
        "trigger": "manual",
        "steps": [
            {"type": "command", "command": "followup"},
            {"type": "command", "command": "payment"},
            {"type": "command", "command": "repurpose {{input}}"},
            {"type": "note", "text": "Weekly founder loop complete — drafts ready for review."},
        ],
    },
)


def _flows_path(data_dir: Path | None = None) -> Path:
    if data_dir is not None:
        return Path(data_dir) / _FLOWS_FILE
    try:
        from .profiles import profile_data_dir

        return profile_data_dir() / _FLOWS_FILE
    except Exception:
        return _cfg.DATA_DIR / _FLOWS_FILE


def _load_store(data_dir: Path | None = None) -> dict:
    path = _flows_path(data_dir)
    base = {"flows": [], "runs": []}
    if not path.is_file():
        return base
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            base["flows"] = list(raw.get("flows") or [])
            base["runs"] = list(raw.get("runs") or [])[-_MAX_RUNS:]
    except Exception:
        pass
    return base


def _save_store(store: dict, data_dir: Path | None = None) -> None:
    path = _flows_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "flows": list(store.get("flows") or [])[:_MAX_FLOWS],
        "runs": list(store.get("runs") or [])[-_MAX_RUNS:],
    }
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


def _clean_slug(raw: str) -> str:
    slug = re.sub(r"[^a-z0-9_-]+", "-", (raw or "").strip().lower()).strip("-")[:40]
    if not _SLUG_RE.fullmatch(slug):
        raise ValueError("Flow ID must be lowercase letters, numbers, '-' or '_'.")
    return slug


def _validate_flow(flow: dict) -> dict:
    if not isinstance(flow, dict):
        raise ValueError("Flow must be a JSON object.")
    name = str(flow.get("name") or "").strip()[:80]
    if not name:
        raise ValueError("Flow name is required.")
    fid = _clean_slug(str(flow.get("id") or name))
    trigger = str(flow.get("trigger") or "manual").strip().lower()
    if trigger not in ("manual", "command", "schedule"):
        trigger = "manual"
    raw_steps = flow.get("steps")
    if not isinstance(raw_steps, list) or not (1 <= len(raw_steps) <= _MAX_STEPS):
        raise ValueError(f"Flow must contain 1 to {_MAX_STEPS} steps.")
    steps: list[dict] = []
    for idx, step in enumerate(raw_steps, 1):
        if not isinstance(step, dict):
            raise ValueError(f"Step {idx} must be an object.")
        stype = str(step.get("type") or "").strip().lower()
        if stype not in _ALLOWED_STEP_TYPES:
            raise ValueError(f"Step {idx} has unsupported type '{stype}'.")
        cleaned = {"type": stype}
        if stype == "command":
            cmd = str(step.get("command") or "").strip()[:300]
            if not cmd:
                raise ValueError(f"Step {idx} (command) needs a 'command' field.")
            cleaned["command"] = cmd
        elif stype == "http_request":
            url = str(step.get("url") or "").strip()[:512]
            if not url:
                raise ValueError(f"Step {idx} (http_request) needs a 'url' field.")
            method = str(step.get("method") or "POST").strip().upper()
            if method not in ("GET", "POST"):
                raise ValueError(f"Step {idx} method must be GET or POST.")
            cleaned["url"] = url
            cleaned["method"] = method
            cleaned["body"] = step.get("body") if isinstance(step.get("body"), (dict, str)) else {"output": "{{last_output}}"}
            cleaned["headers"] = step.get("headers") if isinstance(step.get("headers"), dict) else {}
            cleaned["retries"] = max(0, min(3, int(step.get("retries") or 1)))
        elif stype == "email":
            cleaned["to"] = str(step.get("to") or "").strip()[:200]
            cleaned["subject"] = str(step.get("subject") or "ZenO Flow Update").strip()[:200]
            cleaned["body"] = str(step.get("body") or "{{last_output}}")[:4000]
        elif stype == "if_contains":
            needle = str(step.get("needle") or "").strip()[:200]
            if not needle:
                raise ValueError(f"Step {idx} (if_contains) needs a 'needle' field.")
            cleaned["needle"] = needle
            cleaned["case_sensitive"] = bool(step.get("case_sensitive", False))
        elif stype == "note":
            cleaned["text"] = str(step.get("text") or "{{last_output}}")[:2000]
        steps.append(cleaned)
    return {
        "id": fid,
        "name": name,
        "trigger": trigger,
        "steps": steps,
        "updated_at": datetime.datetime.now().isoformat(timespec="seconds"),
    }


def flow_requires_approval(flow: dict) -> bool:
    """True when any step performs an external side effect (HTTP or email)."""
    return any(str(s.get("type") or "").lower() in _EXTERNAL_TYPES for s in (flow.get("steps") or []))


def list_flows(*, data_dir: Path | None = None) -> dict:
    store = _load_store(data_dir)
    items = []
    for f in store["flows"]:
        items.append({**f, "requires_approval": flow_requires_approval(f)})
    return {"ok": True, "flows": items, "runs": store["runs"][-10:][::-1], "templates": list(STARTER_TEMPLATES)}


def save_flow(flow: dict, *, data_dir: Path | None = None) -> dict:
    clean = _validate_flow(flow)
    store = _load_store(data_dir)
    flows = [f for f in store["flows"] if f.get("id") != clean["id"]]
    flows.append(clean)
    store["flows"] = flows
    _save_store(store, data_dir)
    return {"ok": True, "flow": {**clean, "requires_approval": flow_requires_approval(clean)}}


def delete_flow(flow_id: str, *, data_dir: Path | None = None) -> dict:
    fid = _clean_slug(flow_id)
    store = _load_store(data_dir)
    before = len(store["flows"])
    store["flows"] = [f for f in store["flows"] if f.get("id") != fid]
    if len(store["flows"]) == before:
        return {"ok": False, "detail": f"Flow '{fid}' not found."}
    _save_store(store, data_dir)
    return {"ok": True, "deleted": fid}


def add_starter_template(template_id: str, *, data_dir: Path | None = None) -> dict:
    tid = (template_id or "").strip().lower()
    tpl = next((t for t in STARTER_TEMPLATES if t["id"] == tid), None)
    if tpl is None:
        avail = ", ".join(t["id"] for t in STARTER_TEMPLATES)
        return {"ok": False, "detail": f"Unknown template '{tid}'. Available: {avail}"}
    return save_flow(tpl, data_dir=data_dir)


def get_flow(flow_id: str, *, data_dir: Path | None = None) -> dict | None:
    fid = (flow_id or "").strip().lower()
    for f in _load_store(data_dir)["flows"]:
        if str(f.get("id") or "").lower() == fid:
            return f
    return None


def _render_vars(template: str, ctx: dict[str, str]) -> str:
    return _VAR_RE.sub(lambda m: str(ctx.get(m.group(1), m.group(0))), str(template or ""))


def _render_obj(obj, ctx: dict[str, str]):
    if isinstance(obj, str):
        return _render_vars(obj, ctx)
    if isinstance(obj, dict):
        return {k: _render_obj(v, ctx) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_render_obj(x, ctx) for x in obj]
    return obj


def _run_http(step: dict, ctx: dict[str, str], http_fn: Callable | None = None) -> tuple[bool, str]:
    url = _render_vars(step["url"], ctx)
    safe, reason = is_safe_public_url(url)
    if not safe:
        return False, f"Blocked URL: {reason}"
    method = step.get("method", "POST").upper()
    headers = _render_obj(step.get("headers") or {}, ctx)
    body = _render_obj(step.get("body"), ctx)
    retries = max(0, min(3, int(step.get("retries") or 1)))
    fn = http_fn or requests.request
    last_err = ""
    for attempt in range(retries + 1):
        try:
            kwargs = {"headers": headers, "timeout": 12}
            if method == "POST":
                if isinstance(body, dict):
                    kwargs["json"] = body
                else:
                    kwargs["data"] = str(body)
            resp = fn(method, url, **kwargs)
            code = getattr(resp, "status_code", 0)
            text = str(getattr(resp, "text", "") or "")[:600]
            if 200 <= int(code) < 300:
                return True, f"HTTP {code}: {text}".strip()
            last_err = f"HTTP {code}: {text[:200]}"
        except Exception as exc:
            last_err = str(exc)[:200]
        if attempt < retries:
            time.sleep(0.25 * (attempt + 1))
    return False, f"HTTP request failed: {last_err}"


def run_flow(
    flow_id: str,
    *,
    user_input: str = "",
    data_dir: Path | None = None,
    command_fn: Callable[[str], object] | None = None,
    http_fn: Callable | None = None,
    email_fn: Callable | None = None,
) -> dict:
    """Execute a saved flow sequentially, recording honest per-step results."""
    flow = get_flow(flow_id, data_dir=data_dir)
    if flow is None:
        return {"ok": False, "detail": f"Flow '{flow_id}' not found.", "text": f"Flow '{flow_id}' not found."}

    started = time.monotonic()
    ctx: dict[str, str] = {"input": (user_input or "").strip(), "last_output": (user_input or "").strip()}
    step_logs: list[dict] = []
    overall_ok = True
    stopped_early = False
    approval_id = 0

    for idx, step in enumerate(flow["steps"], 1):
        stype = step["type"]
        t0 = time.monotonic()
        ok = True
        out = ""
        if stype == "command":
            cmd = _render_vars(step["command"], ctx)
            if command_fn is None:
                ok, out = False, "No command executor attached."
            else:
                try:
                    outcome = action_result(command_fn(cmd))
                    out = str(outcome).strip()
                    approval_id = outcome.approval_id if outcome.status == "waiting_approval" else 0
                    ok = outcome.status == "done"
                except Exception as exc:
                    ok, out = False, f"Command error: {str(exc)[:200]}"
        elif stype == "http_request":
            ok, out = _run_http(step, ctx, http_fn=http_fn)
        elif stype == "email":
            to_addr = _render_vars(step.get("to", ""), ctx)
            subj = _render_vars(step.get("subject", "ZenO Flow Update"), ctx)
            body = _render_vars(step.get("body", "{{last_output}}"), ctx)
            if email_fn is None:
                from .email_send import send_email_smtp

                email_fn = send_email_smtp
            try:
                res = email_fn(to_addr, subj, body)
                ok = bool(res.get("ok"))
                out = str(res.get("text") or res.get("detail") or "")
            except Exception as exc:
                ok, out = False, str(exc)[:200]
        elif stype == "if_contains":
            needle = _render_vars(step["needle"], ctx)
            hay = ctx["last_output"]
            hit = (needle in hay) if step.get("case_sensitive") else (needle.lower() in hay.lower())
            if not hit:
                step_logs.append({
                    "step": idx, "type": stype, "ok": True, "stopped": True,
                    "ms": round((time.monotonic() - t0) * 1000),
                    "output": f"Condition not met ('{needle}' not found) — flow stopped cleanly.",
                })
                stopped_early = True
                break
            out = f"Condition matched ('{needle}')."
        elif stype == "note":
            out = _render_vars(step.get("text", "{{last_output}}"), ctx)

        ctx[f"step_{idx}"] = out
        if stype != "if_contains":
            ctx["last_output"] = out
        step_logs.append({
            "step": idx, "type": stype, "ok": ok,
            "ms": round((time.monotonic() - t0) * 1000),
            "output": out[:500],
            **({"status": "waiting_approval", "approval_id": approval_id} if approval_id else {}),
        })
        if not ok:
            overall_ok = False
            break

    duration_ms = round((time.monotonic() - started) * 1000)
    run_record = {
        "flow_id": flow["id"],
        "flow_name": flow["name"],
        "at": datetime.datetime.now().isoformat(timespec="seconds"),
        "ok": overall_ok,
        "status": ("waiting_approval" if approval_id else "stopped" if stopped_early
                   else "done" if overall_ok else "failed"),
        "approval_id": approval_id,
        "stopped_early": stopped_early,
        "duration_ms": duration_ms,
        "steps": step_logs,
    }
    store = _load_store(data_dir)
    store["runs"] = (store.get("runs") or []) + [run_record]
    _save_store(store, data_dir)

    stages = {
        "waiting_approval": f"Waiting for approval #{approval_id}",
        "stopped": "Stopped on condition",
        "done": "Completed",
        "failed": "Failed",
    }[run_record["status"]]
    lines = [
        f"Flow '{flow['name']}' — {stages} ({len(step_logs)} of {len(flow['steps'])} steps, {duration_ms}ms)",
        "Pipeline: " + " → ".join(s["type"].replace("_", " ") for s in step_logs),
    ]
    for s in step_logs:
        tag = "WAIT" if s.get("approval_id") else "PASS" if s["ok"] else "FAIL"
        lines.append(f"  {s['step']}. [{tag}] {s['type']} ({s['ms']}ms): {s['output'][:220]}")
    return {**run_record, "stages": stages, "text": "\n".join(lines)}
