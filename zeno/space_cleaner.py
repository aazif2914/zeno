"""Space cleaner: find reclaimable junk, trash it undoably.

Scan is read-only. Cleaning moves files through workstation.undoable_delete
(Zeno trash + undo stack), never hard-unlinks, and only ever touches regular
files under the scanned roots older than the threshold.
"""
from __future__ import annotations

import os
import tempfile
import time
from pathlib import Path

DEFAULT_OLDER_DAYS = 14
DEFAULT_MIN_BYTES = 1_000_000


def default_roots() -> list[Path]:
    roots = [Path(tempfile.gettempdir()), Path.home() / "Downloads"]
    return [r for r in roots if r.is_dir()]


def scan(roots=None, *, older_than_days: int = DEFAULT_OLDER_DAYS,
         min_bytes: int = DEFAULT_MIN_BYTES, now: float | None = None) -> dict:
    now = time.time() if now is None else now
    cutoff = now - max(0, int(older_than_days)) * 86400
    found: list[dict] = []
    total = 0
    for root in (roots if roots is not None else default_roots()):
        root = Path(root)
        if not root.is_dir():
            continue
        for dirpath, _dirs, files in os.walk(root):
            for name in files:
                path = Path(dirpath) / name
                try:
                    st = path.stat()
                except OSError:
                    continue
                if st.st_size >= min_bytes and st.st_mtime <= cutoff:
                    total += st.st_size
                    found.append({"path": str(path), "size": st.st_size,
                                  "modified_ns": st.st_mtime_ns, "file_id": st.st_ino,
                                  "age_days": round((now - st.st_mtime) / 86400, 1)})
    found.sort(key=lambda f: -f["size"])
    return {"ok": True, "total_bytes": total, "count": len(found),
            "files": found[:50],
            "text": (f"Found {len(found)} reclaimable file(s) totalling "
                     f"{total / 1_000_000:.1f} MB older than {older_than_days} days.")}


def clean(paths, *, confirmed: bool = False) -> dict:
    """Trash the given files (undoable). Without confirmed=True this is a dry run."""
    items = [str(p) for p in (paths or [])]
    if not items:
        return {"ok": False, "detail": "no files to clean"}
    if not confirmed:
        return {"ok": True, "dry_run": True, "count": len(items),
                "detail": f"Would trash {len(items)} file(s). Re-run with confirmation to apply (undoable)."}
    from .workstation import undoable_delete

    results = []
    freed = 0
    for item in items:
        size = Path(item).stat().st_size if Path(item).is_file() else 0
        res = undoable_delete(item)
        if res.get("ok"):
            freed += size
        results.append({"path": item, "ok": bool(res.get("ok")),
                        "detail": res.get("detail", "")})
    done = sum(1 for r in results if r["ok"])
    return {"ok": done == len(results), "cleaned": done, "freed_bytes": freed,
            "detail": f"Trashed {done}/{len(results)} file(s), freed {freed / 1_000_000:.1f} MB (undoable).",
            "results": results}


def clean_reviewed(files: list[dict]) -> dict:
    """Apply the exact reviewed batch and reject changed files before moving any."""
    if not files or len(files) > 10:
        return {"ok": False, "detail": "No valid reviewed cleanup batch."}
    paths = []
    for item in files:
        path = Path(item["path"])
        try:
            st = path.stat()
            if (not path.is_file() or path.is_symlink() or
                    (st.st_size, st.st_mtime_ns, st.st_ino) !=
                    (item["size"], item["modified_ns"], item["file_id"])):
                raise OSError("File no longer matches the preview")
        except OSError:
            return {"ok": False, "detail": f"Cleanup preview is stale. Review a fresh list: {path}"}
        paths.append(str(path))
    return clean(paths, confirmed=True)
