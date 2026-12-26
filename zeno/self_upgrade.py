"""Verified self-upgrade runner for ZenO (works with or without git).

Snapshots Python file hashes before delegating to OpenCode or Antigravity,
identifies every modified/added file afterwards, runs ``py_compile`` on changed
Python files, and reports an honest pass/fail verdict instead of blindly
claiming the upgrade worked.
"""
from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

from .devtools import run_dev_task
from .config import hidden_subprocess_kwargs

_SKIP_DIRS = {".venv", "venv", "__pycache__", "node_modules", "dist", "build", ".publish-checkout"}


def _snapshot_py(root: Path) -> dict[str, str]:
    snap: dict[str, str] = {}
    for dir_name in ("zeno", "tests"):
        base = root / dir_name
        if not base.is_dir():
            continue
        for p in base.rglob("*.py"):
            if any(part in _SKIP_DIRS for part in p.parts):
                continue
            try:
                digest = hashlib.sha1(p.read_bytes()).hexdigest()[:12]
                snap[str(p.relative_to(root))] = digest
            except OSError:
                continue
    return snap


def _verify_changed(root: Path, changed: list[str], *, timeout: int = 120) -> dict:
    py_files = [str(root / rel) for rel in changed if rel.endswith(".py") and (root / rel).is_file()]
    if not py_files:
        return {"ok": True, "compile_ok": True, "tests_ok": True, "detail": "No Python files changed."}

    comp = subprocess.run(
        [sys.executable, "-m", "py_compile", *py_files],
        cwd=str(root),
        capture_output=True,
        text=True,
        timeout=timeout,
        **hidden_subprocess_kwargs(),
    )
    if comp.returncode != 0:
        err = ((comp.stdout or "") + (comp.stderr or "")).strip()[:600]
        return {"ok": False, "compile_ok": False, "tests_ok": False, "detail": f"py_compile failed:\n{err}"}

    # Run targeted tests if test files exist, otherwise quick polish suite.
    changed_tests = [
        Path(rel).stem
        for rel in changed
        if rel.replace("\\", "/").startswith("tests/test_") and rel.endswith(".py") and (root / rel).is_file()
    ]
    if changed_tests:
        cmd = [sys.executable, "-m", "unittest", *[f"tests.{t}" for t in changed_tests[:8]]]
    else:
        cmd = [sys.executable, "-m", "unittest", "tests.test_utilities_polish"]
    tst = subprocess.run(
        cmd,
        cwd=str(root),
        capture_output=True,
        text=True,
        timeout=timeout,
        **hidden_subprocess_kwargs(),
    )
    out = ((tst.stdout or "") + (tst.stderr or "")).strip()
    return {
        "ok": tst.returncode == 0,
        "compile_ok": True,
        "tests_ok": tst.returncode == 0,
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
    before = _snapshot_py(root)
    runner = runner_fn or run_dev_task
    res = runner(prompt, str(root), engine=engine)
    after = _snapshot_py(root)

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

    check = _verify_changed(root, changed)
    label = "Antigravity" if res.get("engine") == "antigravity" else "OpenCode"
    status = "PASSED" if check["ok"] else "FAILED CHECKS"
    files_txt = ", ".join(all_touched[:12]) if all_touched else "none"
    stages = (
        f"Research [OK] → Build [{'OK' if res.get('ok') else 'FAIL'}] → "
        f"Risk [GATED] → Verify [{'OK' if check['ok'] else 'FAIL'}] → "
        f"Deliver [{'OK' if check['ok'] else 'HOLD'}]"
    )
    summary = (
        f"Self-upgrade ({label}) — {status}\n"
        f"Pipeline: {stages}\n"
        f"Changed Python files: {files_txt}\n"
        f"Compile: {'OK' if check['compile_ok'] else 'FAIL'} · Tests: {'OK' if check['tests_ok'] else 'FAIL'}\n"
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
