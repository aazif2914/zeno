"""One-click SQLite-safe backup, verified restore, and Markdown report export."""
from __future__ import annotations

import json
import re
import sqlite3
import tempfile
import time
import zipfile
from datetime import datetime
from pathlib import Path

from .config import DATA_DIR

_BACKUP_ALLOWLIST = ("zeno.db", "domain_brain.sqlite3", "workspace_suite.sqlite3")
_SAFE_NAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,120}$")


def export_report_markdown(title: str, body: str, *, out_dir: Path | None = None) -> dict:
    """Save a clean timestamped Markdown report inside data/reports/."""
    target_dir = Path(out_dir) if out_dir is not None else DATA_DIR / "reports"
    target_dir.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r"[^a-z0-9]+", "-", (title or "report").lower()).strip("-")[:48] or "report"
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    dest = target_dir / f"{slug}-{stamp}.md"
    content = f"# {title.strip()}\n_Generated: {datetime.now().isoformat(timespec='seconds')}_\n\n{body.strip()}\n"
    dest.write_text(content, encoding="utf-8")
    return {"ok": True, "path": str(dest), "name": dest.name, "bytes": dest.stat().st_size}


def _snapshot_sqlite(src: Path, dst: Path) -> None:
    """Copy a live SQLite DB consistently (including WAL data) using sqlite3.backup()."""
    src_conn = sqlite3.connect(str(src), timeout=10.0)
    try:
        dst_conn = sqlite3.connect(str(dst))
        try:
            src_conn.backup(dst_conn)
        finally:
            dst_conn.close()
    finally:
        src_conn.close()


def create_backup(data_dir: Path | None = None, *, backup_dir: Path | None = None) -> dict:
    """Create a zip backup of Zeno's main DB, Second Brain DB, and Suite DB."""
    src_dir = Path(data_dir) if data_dir is not None else DATA_DIR
    out_dir = Path(backup_dir) if backup_dir is not None else src_dir / "backups"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    dest = out_dir / f"zeno-backup-{stamp}.zip"
    included: list[str] = []
    with tempfile.TemporaryDirectory() as td:
        tmp_dir = Path(td)
        with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            for name in _BACKUP_ALLOWLIST:
                candidate = src_dir / name
                if candidate.is_file():
                    snap = tmp_dir / name
                    _snapshot_sqlite(candidate, snap)
                    zf.write(snap, arcname=name)
                    included.append(name)
            manifest = {
                "format": "zeno-backup-v1",
                "created_at": time.time(),
                "files": included,
            }
            zf.writestr("manifest.json", json.dumps(manifest, indent=2))
    return {"ok": True, "path": str(dest), "name": dest.name, "files": included, "bytes": dest.stat().st_size}


def list_backups(data_dir: Path | None = None, *, backup_dir: Path | None = None) -> list[dict]:
    src_dir = Path(data_dir) if data_dir is not None else DATA_DIR
    out_dir = Path(backup_dir) if backup_dir is not None else src_dir / "backups"
    if not out_dir.is_dir():
        return []
    items = []
    for p in sorted(out_dir.glob("*.zip"), key=lambda x: x.stat().st_mtime, reverse=True)[:30]:
        st = p.stat()
        items.append({"name": p.name, "bytes": st.st_size, "created_at": st.st_mtime})
    return items


def restore_backup(filename: str, data_dir: Path | None = None, *, backup_dir: Path | None = None) -> dict:
    """Safely restore an allowlisted backup archive (rejects path traversal)."""
    src_dir = Path(data_dir) if data_dir is not None else DATA_DIR
    out_dir = Path(backup_dir) if backup_dir is not None else src_dir / "backups"
    clean_name = (filename or "").strip()
    if not _SAFE_NAME_RE.match(clean_name) or ".." in clean_name or "/" in clean_name or "\\" in clean_name:
        return {"ok": False, "detail": "Invalid backup filename."}
    archive = (out_dir / clean_name).resolve()
    if not archive.is_file() or archive.parent != out_dir.resolve():
        return {"ok": False, "detail": f"Backup not found: {clean_name}"}
    restored: list[str] = []
    src_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive, "r") as zf:
        names = set(zf.namelist())
        if "manifest.json" not in names:
            return {"ok": False, "detail": "Archive is missing manifest.json."}
        try:
            manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
        except Exception:
            return {"ok": False, "detail": "Corrupt backup manifest."}
        if manifest.get("format") != "zeno-backup-v1":
            return {"ok": False, "detail": "Unsupported backup format."}
        for info in zf.infolist():
            if info.filename == "manifest.json":
                continue
            if info.filename not in _BACKUP_ALLOWLIST:
                return {"ok": False, "detail": f"Unexpected file in backup: {info.filename}"}
        with tempfile.TemporaryDirectory() as td:
            tmp_dir = Path(td)
            for name in _BACKUP_ALLOWLIST:
                if name in names:
                    tmp_db = tmp_dir / name
                    tmp_db.write_bytes(zf.read(name))
                    target_db = src_dir / name
                    _snapshot_sqlite(tmp_db, target_db)
                    restored.append(name)
    return {"ok": True, "name": clean_name, "restored": restored}


def list_artifacts(data_dir: Path | None = None, *, limit: int = 40) -> list[dict]:
    """List generated reports, circulars, audio briefs, and JSONL exports in data/reports/."""
    src_dir = Path(data_dir) if data_dir is not None else DATA_DIR
    reports_dir = src_dir / "reports"
    if not reports_dir.is_dir():
        return []
    allowed = {".md", ".html", ".txt", ".wav", ".mp3", ".jsonl", ".csv", ".json"}
    items: list[dict] = []
    for p in sorted(reports_dir.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
        if p.is_file() and p.suffix.lower() in allowed:
            st = p.stat()
            items.append({
                "name": p.name,
                "ext": p.suffix.lower().lstrip("."),
                "bytes": st.st_size,
                "created_at": st.st_mtime,
                "path": str(p),
            })
        if len(items) >= max(1, min(100, int(limit))):
            break
    return items
