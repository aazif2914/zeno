"""Diagnostic doctor report checking runtime health without exposing secrets."""
from __future__ import annotations

import shutil
import sys
import time
from pathlib import Path

from . import config as _cfg
from .backup import list_backups
from .profiles import active_profile, list_profiles


def run_doctor(brain=None, *, data_dir: Path | None = None) -> dict:
    root = Path(data_dir) if data_dir is not None else _cfg.DATA_DIR
    checks: list[dict] = []

    def _add(name: str, ok: bool, detail: str, status: str | None = None) -> None:
        checks.append({
            "name": name,
            "ok": bool(ok),
            "status": status or ("ok" if ok else "warn"),
            "detail": detail,
        })

    # Python runtime
    py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    _add("Python runtime", sys.version_info >= (3, 10), f"Python {py_ver}")

    # Disk space
    try:
        usage = shutil.disk_usage(str(root if root.exists() else Path.home()))
        free_gb = round(usage.free / (1024 ** 3), 2)
        _add("Disk space", free_gb >= 1.0, f"{free_gb} GB free", "ok" if free_gb >= 2.0 else "warn")
    except Exception as exc:
        _add("Disk space", False, f"Unable to check: {exc}", "warn")

    # Configured provider key NAMES only (never print values)
    try:
        keys = _cfg.load_keys() if hasattr(_cfg, "load_keys") else {}
        configured_names = []
        if isinstance(keys, dict):
            for k, v in keys.items():
                if (isinstance(v, str) and v.strip()) or (isinstance(v, list) and any(str(x).strip() for x in v)):
                    configured_names.append(str(k))
        _add(
            "API key slots",
            bool(configured_names),
            f"{len(configured_names)} configured ({', '.join(configured_names[:8])})"
            if configured_names
            else "No direct API keys saved (OpenCode / local Ollama still available).",
            "ok" if configured_names else "info",
        )
    except Exception as exc:
        _add("API key slots", False, f"Could not inspect key names: {exc}", "warn")

    # OpenCode CLI
    opencode_bin = shutil.which("opencode")
    _add("OpenCode CLI", bool(opencode_bin), opencode_bin or "Not found on PATH", "ok" if opencode_bin else "info")

    # Active profile
    try:
        prof = active_profile(data_dir=root)
        total_prof = len(list_profiles(data_dir=root)["profiles"])
        _add("Workspace profiles", True, f"Active: {prof} ({total_prof} total)")
    except Exception as exc:
        _add("Workspace profiles", False, str(exc), "warn")

    # Second Brain & Suite
    if brain is not None:
        sb = getattr(brain, "second_brain", None)
        if sb is not None:
            try:
                st = sb.stats()
                _add("Second Brain", True, f"{st['total']} entries, {st['links']} links")
            except Exception as exc:
                _add("Second Brain", False, str(exc), "warn")
        suite = getattr(brain, "suite", None)
        if suite is not None:
            try:
                summary = suite.overview() if hasattr(suite, "overview") else {}
                _add("Workspace Suite", True, f"Ready ({len(summary)} metrics)" if summary else "Ready")
            except Exception as exc:
                _add("Workspace Suite", False, str(exc), "warn")

    # Backup freshness alert (> 7 days)
    backups = list_backups(data_dir=root)
    if backups:
        age_days = round((time.time() - float(backups[0]["created_at"])) / 86400.0, 1)
        fresh = age_days <= 7.0
        _add(
            "Backup freshness",
            fresh,
            f"Latest backup {backups[0]['name']} ({age_days} days ago).",
            "ok" if fresh else "warn",
        )
    else:
        _add("Backup freshness", False, "No backup created yet — run Backup in Modes > Backup.", "warn")

    ok_count = sum(1 for c in checks if c["status"] == "ok")
    warn_count = sum(1 for c in checks if c["status"] == "warn")
    return {
        "ok": warn_count == 0,
        "summary": f"{ok_count} ok, {warn_count} attention",
        "checks": checks,
        "checked_at": time.time(),
    }


def format_doctor(report: dict) -> str:
    lines = [f"Zeno Doctor — {report.get('summary', '')}"]
    for c in report.get("checks", []):
        badge = {"ok": "[OK]", "info": "[INFO]", "warn": "[WARN]"}.get(c.get("status", "info"), "[INFO]")
        lines.append(f"{badge} {c['name']}: {c['detail']}")
    return "\n".join(lines)
