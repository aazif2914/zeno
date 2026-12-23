"""Isolated multi-profile vaults (School / Business / Trader / Client / Personal).

The ``default`` profile maps directly to Zeno's root ``DATA_DIR`` so existing
databases and user files are never moved or disrupted. Additional profiles live
in ``DATA_DIR/profiles/<slug>/`` with strict slug validation.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path
from tempfile import NamedTemporaryFile

from . import config as _cfg

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
_REGISTRY_FILE = "profiles.json"


def _root_dir(data_dir: Path | None = None) -> Path:
    return Path(data_dir) if data_dir is not None else _cfg.DATA_DIR


def _registry_path(data_dir: Path | None = None) -> Path:
    return _root_dir(data_dir) / _REGISTRY_FILE


def validate_slug(slug: str) -> str:
    clean = (slug or "").strip().lower()
    if not _SLUG_RE.fullmatch(clean):
        raise ValueError("Profile name must be 1-32 lowercase letters, digits, '-' or '_'.")
    return clean


def _load_registry(data_dir: Path | None = None) -> dict:
    path = _registry_path(data_dir)
    base = {
        "active": "default",
        "profiles": {
            "default": {"slug": "default", "label": "Default Workspace", "mode": "default", "created_at": 0.0}
        },
    }
    if not path.is_file():
        return base
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return base
    if not isinstance(raw, dict):
        return base
    profiles = raw.get("profiles")
    if isinstance(profiles, dict):
        base["profiles"].update({k: v for k, v in profiles.items() if _SLUG_RE.fullmatch(str(k)) and isinstance(v, dict)})
    active = str(raw.get("active") or "default").strip().lower()
    if active in base["profiles"]:
        base["active"] = active
    return base


def _save_registry(reg: dict, data_dir: Path | None = None) -> None:
    path = _registry_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as file:
        pending = Path(file.name)
        try:
            json.dump(reg, file, indent=2)
        except (OSError, TypeError):
            file.close()
            pending.unlink(missing_ok=True)
            raise
    try:
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)


def list_profiles(*, data_dir: Path | None = None) -> dict:
    reg = _load_registry(data_dir)
    items = []
    for slug, meta in reg["profiles"].items():
        pdir = profile_data_dir(slug, data_dir=data_dir)
        items.append({
            "slug": slug,
            "label": str(meta.get("label") or slug.title()),
            "mode": str(meta.get("mode") or "default"),
            "active": slug == reg["active"],
            "path": str(pdir),
            "exists": pdir.exists(),
        })
    items.sort(key=lambda x: (0 if x["slug"] == "default" else 1, x["slug"]))
    return {"active": reg["active"], "profiles": items}


def active_profile(*, data_dir: Path | None = None) -> str:
    return _load_registry(data_dir)["active"]


def profile_data_dir(slug: str | None = None, *, data_dir: Path | None = None) -> Path:
    root = _root_dir(data_dir)
    chosen = validate_slug(slug) if slug is not None else active_profile(data_dir=root)
    if chosen == "default":
        return root
    target = (root / "profiles" / chosen).resolve()
    profiles_root = (root / "profiles").resolve()
    if profiles_root not in target.parents:
        raise ValueError("Invalid profile path.")
    return target


def create_profile(slug: str, label: str = "", mode: str = "default", *, data_dir: Path | None = None) -> dict:
    clean = validate_slug(slug)
    reg = _load_registry(data_dir)
    if clean not in reg["profiles"]:
        reg["profiles"][clean] = {
            "slug": clean,
            "label": (label or clean.replace("-", " ").replace("_", " ").title()).strip()[:60],
            "mode": (mode or "default").strip().lower()[:24],
            "created_at": time.time(),
        }
        _save_registry(reg, data_dir)
    target = profile_data_dir(clean, data_dir=data_dir)
    target.mkdir(parents=True, exist_ok=True)
    return {"ok": True, "slug": clean, "label": reg["profiles"][clean]["label"], "path": str(target)}


def set_active_profile(slug: str, *, data_dir: Path | None = None) -> dict:
    clean = validate_slug(slug)
    reg = _load_registry(data_dir)
    if clean not in reg["profiles"]:
        return {"ok": False, "detail": f"Profile '{clean}' does not exist."}
    target = profile_data_dir(clean, data_dir=data_dir)
    target.mkdir(parents=True, exist_ok=True)
    reg["active"] = clean
    _save_registry(reg, data_dir)
    return {"ok": True, "active": clean, "path": str(target)}


def open_workspace_memory(*, data_dir: Path | None = None):
    from .memory import Memory, _workspace_database

    root = data_dir if data_dir is not None else _workspace_database().parent
    slug = active_profile(data_dir=root)
    if slug == "default" and data_dir is None:
        return Memory()
    directory = profile_data_dir(slug, data_dir=root)
    return Memory(directory / "zeno.db", profile_root=root, workspace_slug=slug)


def workspace_profiles(memory) -> dict:
    return {**list_profiles(data_dir=memory.profile_root), "current": memory.workspace_slug}
