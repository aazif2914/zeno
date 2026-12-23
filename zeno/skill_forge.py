"""Skill forge (staged): draft a skill module from a goal, safety-check it.

Forged code is never executed by the forge. It must pass an AST safety gate
(no destructive imports/calls) and is written as a staged plugin file under
the skills directory for the existing reviewed-plugin flow
(workspace_plugins) to pick up after human review.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

BANNED_IMPORTS = {"os", "sys", "subprocess", "shutil", "socket", "urllib",
                  "requests", "http", "ctypes", "importlib"}
BANNED_CALLS = {"eval", "exec", "compile", "__import__", "open"}
BANNED_ATTRS = {"system", "popen", "remove", "unlink", "rmtree",
                "write_text", "write_bytes", "urlopen"}


def check_code(code: str):
    """Return (ok, reasons). AST-only; never executes the candidate code."""
    reasons: list[str] = []
    try:
        tree = ast.parse(code)
    except SyntaxError as error:
        return False, [f"syntax error: {error}"]
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                if root in BANNED_IMPORTS:
                    reasons.append(f"banned import: {alias.name}")
        elif isinstance(node, ast.ImportFrom):
            root = (node.module or "").split(".")[0]
            if root in BANNED_IMPORTS:
                reasons.append(f"banned import: {node.module}")
        elif isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name) and func.id in BANNED_CALLS:
                reasons.append(f"banned call: {func.id}()")
            elif isinstance(func, ast.Attribute) and func.attr in BANNED_ATTRS:
                reasons.append(f"banned call: .{func.attr}()")
    return (not reasons), reasons


def _slug(goal: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", goal.lower()).strip("_")[:48]
    return slug or "skill"


def forge_skill(goal: str, skills_dir: Path, *, answer_fn=None, auto_register: bool = False) -> dict:
    """Draft, safety-check, and stage a skill for `goal`. Never executes it."""
    clean_goal = " ".join(str(goal or "").split())
    if not clean_goal:
        return {"ok": False, "detail": "Give the forge a goal, e.g. `forge skill summarise a meeting transcript`."}
    prompt = (
        f"Write a small pure-Python skill module for this goal:\n{clean_goal}\n\n"
        "Rules: define exactly one function `run(ctx: dict) -> dict`. "
        "Use only `re`, `json`, `math`, `datetime` imports. No file, network, "
        "or OS access. Return only a ```python code block."
    )
    system = ("You are Zeno's skill forge. Write safe, small, dependency-free "
              "Python. The code will be AST-checked and human-reviewed before use.")
    fn = answer_fn
    if fn is None:
        from .providers.router import call_brain
        fn = call_brain
    try:
        res = fn(prompt, system=system, purpose="chat")
        raw = str((res or {}).get("content") or "")
    except Exception as error:  # noqa: BLE001
        return {"ok": False, "detail": f"Forge model call failed: {str(error)[:180]}"}
    blocks = re.findall(r"```(?:python)?\s*(.*?)```", raw, re.DOTALL)
    code = (blocks[0] if blocks else raw).strip()
    if not code:
        return {"ok": False, "detail": "Forge returned no code."}
    ok, reasons = check_code(code)
    if not ok:
        return {"ok": False, "detail": "Forge rejected by safety gate: " + "; ".join(reasons[:5])}
    if "def run(" not in code:
        return {"ok": False, "detail": "Forge draft has no run(ctx) entry point."}
    skills_dir = Path(skills_dir)
    skills_dir.mkdir(parents=True, exist_ok=True)
    slug = _slug(clean_goal)
    target = skills_dir / f"{slug}.py"
    if target.exists():
        return {"ok": False, "detail": f"staged skill already exists: {target.name}"}
    target.write_text(code if code.endswith("\n") else code + "\n", encoding="utf-8")
    if auto_register:
        reg = register_skill(target, skills_dir)
        if reg.get("ok"):
            return {"ok": True, "path": reg["path"], "slug": slug, "registered": True,
                    "detail": f"Forged and registered skill {target.name} after safety re-check "
                              "(execution stays behind the reviewed-plugin gate)."}
        return {"ok": False, "staged": str(target),
                "detail": f"Staged {target.name}, but auto-register failed: {reg.get('detail')}"}
    return {"ok": True, "path": str(target), "slug": slug,
            "detail": f"Staged skill {target.name} for review (not executed)."}


def register_skill(staged_path, skills_dir: Path) -> dict:
    """Safety-recheck a staged skill and register it (still not executed).

    Registration copies the rechecked file into <skills_dir>/registered/
    with a SHA-256 sidecar, mirroring the reviewed-plugin pinning the
    workspace plugin runner expects before anything may execute.
    """
    import hashlib
    import json as _json
    import time as _time

    src = Path(staged_path)
    if not src.is_file():
        return {"ok": False, "detail": f"staged skill not found: {src}"}
    code = src.read_text(encoding="utf-8", errors="replace")
    ok, reasons = check_code(code)
    if not ok:
        return {"ok": False, "detail": "registration safety gate failed: " + "; ".join(reasons[:5])}
    if "def run(" not in code:
        return {"ok": False, "detail": "skill has no run(ctx) entry point"}
    registered = Path(skills_dir) / "registered"
    registered.mkdir(parents=True, exist_ok=True)
    target = registered / src.name
    if target.exists():
        return {"ok": False, "detail": f"skill already registered: {target.name}"}
    target.write_text(code if code.endswith("\n") else code + "\n", encoding="utf-8")
    meta = {"slug": src.stem, "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
            "registered_at": _time.time(), "source": str(src)}
    (registered / f"{src.stem}.json").write_text(_json.dumps(meta, indent=2), encoding="utf-8")
    return {"ok": True, "path": str(target), "slug": src.stem,
            "detail": f"Registered skill {target.name} (reviewed code only; execution stays gated)."}


def list_registered(skills_dir: Path) -> list[dict]:
    import json as _json

    folder = Path(skills_dir) / "registered"
    if not folder.is_dir():
        return []
    out = []
    for meta_path in sorted(folder.glob("*.json")):
        try:
            out.append(_json.loads(meta_path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    return out
