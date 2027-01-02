"""Verified self-upgrade runner for ZenO (works with or without git).

Snapshots Python file hashes before delegating to OpenCode or Antigravity,
identifies every modified/added file afterwards, runs ``py_compile`` on changed
Python files, and reports an honest pass/fail verdict instead of blindly
claiming the upgrade worked.
"""
from __future__ import annotations

import hashlib
import re
import shutil
import subprocess
import sys
from pathlib import Path

from .devtools import run_dev_task
from .config import hidden_subprocess_kwargs

_SKIP_DIRS = {".venv", "venv", "__pycache__", "node_modules", "dist", "build", ".publish-checkout"}


def _snapshot(root: Path) -> dict[str, str]:
    snap: dict[str, str] = {}
    for p in root.glob("*.py"):
        if p.is_file() and not p.is_symlink():
            snap[p.name] = hashlib.sha256(p.read_bytes()).hexdigest()
    for dir_name in ("zeno", "tests", "scripts"):
        base = root / dir_name
        if not base.is_dir():
            continue
        for p in base.rglob("*"):
            if not p.is_file() or p.is_symlink() or p.suffix.lower() not in {".py",".js",".mjs",".css",".html",".json",".md"}:
                continue
            if any(part in _SKIP_DIRS for part in p.parts):
                continue
            try:
                digest = hashlib.sha256(p.read_bytes()).hexdigest()
                snap[str(p.relative_to(root))] = digest
            except OSError:
                continue
    return snap


def _verify_changed(root: Path, changed: list[str], *, timeout: int = 120) -> dict:
    py_files = [str(root / rel) for rel in changed if rel.endswith(".py") and (root / rel).is_file()]
    def incomplete(reason):
        return {"ok":False, "compile_ok":None, "tests_ok":None, "detail":reason}

    if not changed or getattr(sys,"frozen",False):
        return incomplete("Verification requires a source checkout and changed files.")
    ui = False
    for rel in changed:
        path = root / rel
        ext = path.suffix.lower()
        if ext in (".js",".mjs"):
            ui = True
            node = shutil.which("node")
            if not node:
                return incomplete("Node.js is required to check changed scripts.")
            check = subprocess.run([node,"--check",str(path)],cwd=root, capture_output=True,
                    text=True,timeout=timeout,**hidden_subprocess_kwargs())
            if check.returncode:
                return dict(ok=False,compile_ok=False,tests_ok=None,detail=check.stderr[-500:])
        elif ext in (".html",".css"):
            ui = True
            if not path.read_text("utf8").strip():
                return incomplete(f"Empty interface file: {rel}")
        elif ext != ".py":
            return incomplete(f"Manual review required for {rel}")

    comp = py_files and subprocess.run(
        [sys.executable, "-m", "py_compile", *py_files],
        cwd=str(root),
        capture_output=True,
        text=True,
        timeout=timeout,
        **hidden_subprocess_kwargs(),
    )
    if comp and comp.returncode != 0:
        err = ((comp.stdout or "") + (comp.stderr or "")).strip()[:600]
        return {"ok": False, "compile_ok": False, "tests_ok": None, "detail": f"py_compile failed:\n{err}"}

    # Never use an unrelated passing smoke test as evidence for a change.
    changed_tests = [
        ".".join(Path(rel).with_suffix("").parts)
        for rel in changed
        if rel.replace("\\", "/").startswith("tests/test_") and rel.endswith(".py") and (root / rel).is_file()
    ]
    if ui:
        if not (root/"tests/test_dashboard.py").is_file():
            return incomplete("No dashboard test suite available for UI changes.")
        changed_tests.append("tests.test_dashboard")
    for rel in changed:
        path = Path(rel)
        if path.suffix==".py" and path.parts[0]!="tests":
            target = "test_"+path.stem
            if (root/"tests"/(target+".py")).is_file():
                changed_tests.append("tests."+target)
            elif not any(t != "tests.test_dashboard" for t in changed_tests):
                return incomplete(f"No matching tests for {rel}. Add a regression test.")
    if not changed_tests:
        return incomplete("No targeted tests found.")
    cmd = [sys.executable, "-B", "-m", "unittest", *sorted(set(changed_tests))]
    tst = subprocess.run(
        cmd,
        cwd=str(root),
        capture_output=True,
        text=True,
        timeout=timeout,
        **hidden_subprocess_kwargs(),
    )
    out = ((tst.stdout or "") + (tst.stderr or "")).strip()
    ran = re.search(r"^Ran (\d+) tests? in ", tst.stderr or "", re.M)
    skipped = re.search(r"skipped=(\d+)", tst.stderr or "")
    passed = tst.returncode == 0 and bool(ran) and int(ran[1]) > (int(skipped[1]) if skipped else 0)
    return {
        "ok": passed,
        "compile_ok": True,
        "tests_ok": passed,
        "detail": out[-600:],
    }


def run_verified_self_upgrade(
    prompt: str,
    repo_root: str | Path,
    *,
    engine: str = "auto",
    runner_fn=None,
) -> dict:
    """Delegate a self-upgrade, detect changed files, and verify compile + tests."""
    root = Path(repo_root).resolve()
    before = _snapshot(root)
    runner = runner_fn or run_dev_task
    res = runner(prompt, str(root), engine=engine)
    after = _snapshot(root)

    changed = sorted(k for k, v in after.items() if before.get(k) != v)
    removed = sorted(k for k in before if k not in after)
    all_touched = changed + [f"{k} (deleted)" for k in removed]

    if not res.get("ok"):
        return {
            "ok": False,
            "engine": res.get("engine", engine),
            "changed": all_touched,
            "verified": False,
            "detail": res.get("detail") or res.get("output", "")[:400],
            "text": (
                f"Self-upgrade failed ({res.get('engine', engine)}): "
                f"{res.get('detail') or res.get('output', '')[:400]}"
            ),
        }

    try:
        if removed:
            check = dict(ok=False, compile_ok=None, tests_ok=None, detail="Deleted files require manual review.")
        else:
            check = _verify_changed(root, changed)
    except (OSError, subprocess.TimeoutExpired):
        check = dict(ok=False, compile_ok=None, tests_ok=None, detail="Verification unavailable or timed out.")
    label = "Antigravity" if res.get("engine") == "antigravity" else "OpenCode"
    status = "TARGETED CHECKS PASSED" if check["ok"] else "FAILED CHECKS"
    files_txt = ", ".join(all_touched[:12]) if all_touched else "none"
    verdict = {True: "OK", False: "FAIL", None: "unverified"}
    summary = (
        f"Self-upgrade ({label}) — {status}\n"
        f"Changed files: {files_txt}\n"
        f"Compile: {verdict[check['compile_ok']]} · Targeted tests: {verdict[check['tests_ok']]}\n"
        f"Verification output:\n{check['detail'][:500]}"
    )
    if res.get("output"):
        summary += f"\n\nAgent summary:\n{str(res['output'])[:800]}"

    return {
        "ok": bool(check["ok"]),
        "engine": res.get("engine", engine),
        "changed": all_touched,
        "verified": bool(check["ok"]),
        "compile_ok": bool(check["compile_ok"]),
        "tests_ok": bool(check["tests_ok"]),
        "detail": check["detail"],
        "text": summary,
    }
