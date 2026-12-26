"""Safe temp/cache cleaner (preview-first, approval-gated, zero extra deps).

Scans ONLY verified OS temp directories (never Documents, Downloads, Desktop,
or ZenO's workspace). Deletion skips locked files gracefully and targets only
files older than ``min_age_hours`` so active apps are never disrupted.
"""
from __future__ import annotations

import os
import tempfile
import time
from pathlib import Path


def _allowed_temp_roots() -> list[Path]:
    roots: list[Path] = []
    seen: set[str] = set()
    candidates = [tempfile.gettempdir(), os.environ.get("TEMP", ""), os.environ.get("TMP", "")]
    for raw in candidates:
        if not raw:
            continue
        try:
            p = Path(raw).resolve()
        except OSError:
            continue
        key = str(p).lower()
        if p.is_dir() and key not in seen:
            seen.add(key)
            roots.append(p)
    return roots


def _fmt_mb(num_bytes: int) -> str:
    return f"{num_bytes / (1024 * 1024):.1f} MB"


def scan_temp_cache(
    *,
    roots: list[Path] | None = None,
    min_age_hours: float = 24.0,
    max_files: int = 5000,
) -> dict:
    """Read-only preview of reclaimable stale temp files."""
    target_roots = [Path(r).resolve() for r in roots] if roots is not None else _allowed_temp_roots()
    cutoff = time.time() - max(0.0, float(min_age_hours)) * 3600.0
    file_count = 0
    total_bytes = 0
    scanned = 0
    for root in target_roots:
        if not root.is_dir():
            continue
        for dirpath, _dirnames, filenames in os.walk(root):
            for fname in filenames:
                if scanned >= max_files:
                    break
                scanned += 1
                fpath = Path(dirpath) / fname
                try:
                    st = fpath.stat()
                except OSError:
                    continue
                if st.st_mtime <= cutoff:
                    file_count += 1
                    total_bytes += st.st_size
            if scanned >= max_files:
                break
    return {
        "ok": True,
        "roots": [str(r) for r in target_roots],
        "files": file_count,
        "bytes": total_bytes,
        "mb": round(total_bytes / (1024 * 1024), 2),
        "min_age_hours": float(min_age_hours),
        "text": (
            f"Temp cache preview: {file_count} stale file(s) ({_fmt_mb(total_bytes)}) "
            f"older than {min_age_hours:g}h.\n"
            "Nothing was deleted. Run `clean pc` to queue approval for safe cleanup."
        ),
    }


def clean_temp_cache(
    *,
    roots: list[Path] | None = None,
    min_age_hours: float = 24.0,
    max_files: int = 5000,
) -> dict:
    """Delete stale files inside temp directories only (approval-gated by caller)."""
    target_roots = [Path(r).resolve() for r in roots] if roots is not None else _allowed_temp_roots()
    cutoff = time.time() - max(0.0, float(min_age_hours)) * 3600.0
    deleted = 0
    skipped = 0
    freed = 0
    scanned = 0
    for root in target_roots:
        if not root.is_dir():
            continue
        for dirpath, _dirnames, filenames in os.walk(root):
            for fname in filenames:
                if scanned >= max_files:
                    break
                scanned += 1
                fpath = Path(dirpath) / fname
                try:
                    st = fpath.stat()
                    if st.st_mtime > cutoff:
                        continue
                    fpath.unlink()
                    deleted += 1
                    freed += st.st_size
                except OSError:
                    skipped += 1
            if scanned >= max_files:
                break
    return {
        "ok": True,
        "deleted": deleted,
        "skipped": skipped,
        "bytes": freed,
        "mb": round(freed / (1024 * 1024), 2),
        "text": (
            f"Cleanup complete: deleted {deleted} file(s), freed {_fmt_mb(freed)}"
            + (f" ({skipped} locked/skipped)." if skipped else ".")
        ),
    }
