"""Update checks against GitHub (read-only check; apply is git pull --ff-only)."""
from __future__ import annotations

import os
import subprocess

import requests

from .config import ROOT

_REPO = "aazif2914/zeno"


def check_latest() -> dict:
    try:
        r = requests.get(f"https://api.github.com/repos/{_REPO}/commits/main",
                         headers={"User-Agent": "ZENO updater", "Accept": "application/vnd.github+json"},
                         timeout=25)
        r.raise_for_status()
        data = r.json()
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "detail": f"update check failed: {str(e)[:200]}"}
    sha = data.get("sha") or ""
    msg = ((data.get("commit") or {}).get("message") or "").splitlines()
    return {"ok": True, "sha": sha[:12], "message": msg[0] if msg else "",
            "date": ((data.get("commit") or {}).get("committer") or {}).get("date"),
            "note": "Run `update apply` (deploy policy) to fast-forward a git checkout."}


def check_for_update(current_version: str = "") -> dict:
    """Safe read-only check against GitHub Releases latest tag (never auto-executes)."""
    from . import __version__ as _pkg_ver

    cur = (current_version or _pkg_ver or "0.0.0").lstrip("v").strip()
    try:
        r = requests.get(
            f"https://api.github.com/repos/{_REPO}/releases/latest",
            headers={"User-Agent": "ZENO updater", "Accept": "application/vnd.github+json"},
            timeout=10,
        )
        if r.status_code == 404:
            return {"ok": True, "update_available": False, "current": cur, "latest": cur,
                    "detail": "No GitHub release published yet."}
        r.raise_for_status()
        data = r.json()
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "current": cur, "detail": f"Update check failed: {str(exc)[:180]}"}
    latest_tag = str(data.get("tag_name") or "").strip()
    latest = latest_tag.lstrip("v").strip()
    url = str(data.get("html_url") or f"https://github.com/{_REPO}/releases")
    try:
        cur_t = tuple(int(p) for p in cur.split(".")[:3] if p.isdigit())
        lat_t = tuple(int(p) for p in latest.split(".")[:3] if p.isdigit())
        available = bool(lat_t and cur_t and lat_t > cur_t)
    except Exception:
        available = bool(latest and latest != cur)
    return {
        "ok": True,
        "current": cur,
        "latest": latest or cur,
        "tag": latest_tag,
        "update_available": available,
        "url": url,
        "name": str(data.get("name") or latest_tag),
    }


def apply_update() -> dict:
    if not (ROOT / ".git").exists():
        url = f"https://github.com/{_REPO}/releases/latest"
        if os.name == "nt":
            url += "/download/ZenoSetup-x64.exe"
            return {"ok": False, "url": url, "detail": f"Close Zeno and run the latest Windows installer. Download ZenoSetup-x64.exe at {url}"}
        return {"ok": False, "url": url, "detail": f"Get the latest release at {url}"}
    r = subprocess.run(["git", "-C", str(ROOT), "pull", "--ff-only"],
                       capture_output=True, text=True, timeout=300)
    out = ((r.stdout or "") + (r.stderr or "")).strip()
    return {"ok": r.returncode == 0, "detail": out[:500] or "already up to date"}
