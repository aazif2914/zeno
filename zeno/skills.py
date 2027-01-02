"""Generate reviewable Python drafts and run only explicitly approved drafts.

Drafts are stored without execution. A reviewed run uses the owner's OS
permissions and checks the approved file digest again in the child process.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
import threading
from pathlib import Path

from .config import DATA_DIR, hidden_subprocess_kwargs

SKILLS_DIR = DATA_DIR / "skills"
REGISTRY_FILE = SKILLS_DIR / "registry.json"
_EXECUTION_TIMEOUT = 25
_REGISTRY_LOCK = threading.Lock()

def _slug(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", (name or "skill").lower()).strip("_")
    return (s or "skill")[:40]


def _folder(memory=None):
    import hashlib
    slug = getattr(memory, "workspace_slug", "default")
    if slug == "default":
        return SKILLS_DIR
    root = getattr(memory, "profile_root", None) or DATA_DIR
    return Path(root) / "skills" / hashlib.sha256(slug.encode()).hexdigest()


def _registry(memory):
    folder = _folder(memory)
    return REGISTRY_FILE if folder == SKILLS_DIR else folder / "registry.json"


def _load_registry(memory=None) -> dict:
    registry = _registry(memory)
    try:
        return json.loads(registry.read_text(encoding="utf-8")) if registry.exists() else {}
    except (OSError, ValueError):
        return {}


def _save_registry(reg: dict, memory=None) -> None:
    import tempfile
    path = _registry(memory)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf8") as tmp:
        json.dump(reg, tmp, indent=2)
    try:
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def _run_reviewed_skill(path: Path, query: str, digest: str) -> dict:
    snippet = """
import hashlib
import sys
from pathlib import Path

path = Path(sys.argv[1])
source = path.read_bytes()
if hashlib.sha256(source).hexdigest() != sys.argv[2]:
    sys.exit("The skill draft changed after approval.")
module = {"__name__": "skillmod", "__file__": str(path)}
exec(compile(source, str(path), "exec"), module)
print(module["run"](sys.argv[3]))
"""
    if getattr(sys, "frozen", False):
        launcher = Path(os.environ.get("WINDIR", r"C:\Windows")) / "py.exe"
        py_cmd = [str(launcher), "-3"] if launcher.is_file() else (
            [shutil.which("python") or shutil.which("python3") or ""]
        )
        if not py_cmd[0]:
            return {"ok": False, "output": "", "error": "Python runtime not found to run skill drafts."}
    else:
        py_cmd = [sys.executable]
    try:
        r = subprocess.run([*py_cmd, "-c", snippet, str(path), digest, query],
                           capture_output=True, text=True, timeout=_EXECUTION_TIMEOUT,
                           cwd=str(path.parent), **hidden_subprocess_kwargs())
        return {"ok": r.returncode == 0, "output": (r.stdout or "").strip()[:2000],
                "error": (r.stderr or "").strip()[:500]}
    except subprocess.TimeoutExpired:
        return {"ok": False, "output": "", "error": "skill timed out"}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "output": "", "error": str(e)[:300]}


def _generate(name: str, description: str, generate) -> str:
    if generate is not None:
        code = generate(name, description) or ""
    else:
        try:
            from .providers.router import call_brain

            prompt = (
                f"Write a small Python module defining run(query: str) -> str that fulfils this skill.\n"
                f"Skill name: {name}\nSkill purpose: {description}\n"
                "Rules: stdlib only, no network, no file writes outside the current directory, "
                "return a short plain-text result. Output only Python code.")
            res = call_brain(prompt, system="You output only valid Python code.", purpose="complex")
            code = res.get("content") or ""
            m = re.search(r"```(?:python)?\n(.*?)```", code, re.S)
            if m:
                code = m.group(1)
        except Exception:
            code = ""
    if "def run(" not in code:
        return ""
    return code


def forge_skill(name: str, description: str, generate=None, *, memory=None) -> dict:
    """Save a valid Python draft without importing or running it."""
    import ast

    if not name.strip() or not description.strip():
        return {"ok": False, "detail": "Skill name and purpose are required."}
    slug = _slug(name)
    code = _generate(slug, description, generate)
    if not code:
        return {"ok": False, "detail": "The generator returned no skill draft."}
    try:
        tree = ast.parse(code)
    except SyntaxError as error:
        return {"ok": False, "detail": f"Invalid Python on line {error.lineno}."}
    if not any(isinstance(node, ast.FunctionDef) and node.name == "run" for node in tree.body):
        return {"ok": False, "detail": "The draft requires a top-level run(query) function."}
    with _REGISTRY_LOCK:
        return _register(memory, slug, code, description)


def _register(memory, slug, code, description):
    folder = _folder(memory)
    folder.mkdir(parents=True, exist_ok=True)
    if (folder / f"{slug}.py").exists():
        return {"ok": False, "detail": "A draft already exists with that name. Choose a new name."}
    dest = folder / f"{slug}.py"
    try:
        with dest.open("x", encoding="utf-8") as file:
            file.write(code)
    except FileExistsError:
        return {"ok": False, "detail": "This draft already exists."}
    registry = _load_registry(memory)
    registry[slug] = {"name": slug, "description": (description or "")[:200],
                      "path": str(dest), "created_at": time.time(),
                      "status": "draft"}
    _save_registry(registry, memory)
    return {"ok": True, "skill": slug, "path": str(dest), "status": "draft"}


def list_skills(memory=None) -> list[dict]:
    return sorted(_load_registry(memory).values(), key=lambda s: s.get("name", ""))


def draft_for_review(name: str, memory=None) -> dict | None:
    import hashlib

    entry = _load_registry(memory).get(_slug(name))
    if not entry:
        return None
    path = _folder(memory) / f"{_slug(name)}.py"
    if not path.is_file() or path.is_symlink():
        return None
    return {"path": str(path), "digest": hashlib.sha256(path.read_bytes()).hexdigest()}


def run_skill(name: str, query: str, *, approved_digest: str = "", memory=None) -> dict:
    approved = draft_for_review(name, memory)
    if not approved or not approved_digest or approved["digest"] != approved_digest:
        return {"ok": False, "detail": "Review and approve the current skill draft before running it."}
    r = _run_reviewed_skill(Path(approved["path"]), query or "", approved_digest)
    return {"ok": r["ok"], "skill": _slug(name), "output": r["output"],
            "detail": r["error"] if not r["ok"] else ""}
