"""Phase J — developer & life utilities: git sentinel, dev task delegation,
code summary, game checker, flight finder (link builder), bounty watcher.

`dev task` delegates to the local `opencode run` CLI after approval —
ZENO itself never edits code silently.
"""
from __future__ import annotations

import shutil
import os
import subprocess
import time
from pathlib import Path
from urllib.parse import quote_plus

import requests

from .config import hidden_subprocess_kwargs, DATA_DIR


def git_check(path: str = ".") -> dict:
    p = Path(path).expanduser()
    if not (p / ".git").exists() and not _is_git_dir(p):
        return {"ok": False, "detail": f"not a git repo: {p}"}
    def run(*args):
        r = subprocess.run(["git", "-C", str(p), *args], capture_output=True,
                           text=True, timeout=30, **hidden_subprocess_kwargs())
        return (r.stdout or "").strip()
    branch = run("rev-parse", "--abbrev-ref", "HEAD")
    status = run("status", "--short")
    ahead = run("rev-list", "--count", "origin/HEAD..HEAD") if branch else ""
    try:
        ahead_n = int(ahead)
    except ValueError:
        ahead_n = None
    return {"ok": True, "path": str(p), "branch": branch,
            "dirty": bool(status), "changed_files": len(status.splitlines()) if status else 0,
            "commits_ahead": ahead_n, "dirty_sample": status[:300]}


def _is_git_dir(p: Path) -> bool:
    r = subprocess.run(["git", "-C", str(p), "rev-parse", "--is-inside-work-tree"],
                       capture_output=True, text=True, timeout=15, **hidden_subprocess_kwargs())
    return (r.stdout or "").strip() == "true"


def code_summarize(path: str = ".", max_files: int = 40) -> dict:
    p = Path(path).expanduser()
    if not p.exists():
        return {"ok": False, "detail": f"not found: {p}"}
    exts = {".py", ".js", ".ts", ".tsx", ".go", ".rs", ".java", ".md"}
    files = [f for f in p.rglob("*") if f.is_file() and f.suffix in exts
             and ".venv" not in f.parts and "__pycache__" not in f.parts]
    todos = []
    languages: dict[str, int] = {}
    symbols: list[str] = []
    for f in files[:200]:
        languages[f.suffix] = languages.get(f.suffix, 0) + 1
        try:
            for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
                if "TODO" in line or "FIXME" in line:
                    todos.append(f"{f.name}: {line.strip()[:100]}")
                if len(symbols) < 25 and f.suffix == ".py":
                    s = line.strip()
                    if s.startswith(("def ", "class ", "async def ")):
                        symbols.append(f"{f.name}: {s[:80]}")
        except OSError:
            continue
        if len(todos) >= 10 and len(symbols) >= 25:
            break
    readme = ""
    for cand in ("README.md", "readme.md"):
        if (p / cand).exists():
            readme = (p / cand).read_text(encoding="utf-8", errors="replace")[:300]
            break
    return {"ok": True, "path": str(p), "files_sampled": min(len(files), 200),
            "total_matching_files": len(files),
            "sample": [str(f.relative_to(p)) for f in files[:max_files]],
            "languages": languages, "symbols": symbols[:25],
            "todos_or_fixmes": todos[:10], "readme_head": readme}


def deploy_staging(path: str = ".", branch: str = "staging") -> dict:
    """Push HEAD to a staging branch on origin (the deploy target ZENO uses).

    Production deploys stay out of scope: this only ever pushes to `branch`.
    """
    p = Path(path).expanduser()
    if not _is_git_dir(p):
        return {"ok": False, "detail": f"not a git repo: {p}"}
    try:
        r = subprocess.run(["git", "-C", str(p), "push", "origin", f"HEAD:{branch}"],
                           capture_output=True, text=True, timeout=300, **hidden_subprocess_kwargs())
        out = ((r.stdout or "") + (r.stderr or "")).strip()
        return {"ok": r.returncode == 0, "target": branch,
                "detail": out[:500] or ("pushed" if r.returncode == 0 else "push failed")}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "detail": str(e)[:250]}


def find_opencode_cli() -> str:
    exe = shutil.which("opencode")
    if os.name == "nt" and (not exe or Path(exe).suffix.lower() in (".cmd",".bat",".ps1")):
        native = Path(os.environ.get("APPDATA","")) / "npm/node_modules/opencode-ai/bin/opencode.exe"
        if native.is_absolute() and native.is_file():
            return str(native)
    if not exe:
        from .opencode_setup import extracted_cli_path
        tools_bin = extracted_cli_path()
        exe = str(tools_bin) if tools_bin.exists() else ""
    if not exe:
        try:
            from .providers.opencode_service import find_desktop_cli

            exe = find_desktop_cli() or ""
        except Exception:
            exe = ""
    return exe or ""


def find_antigravity_cli() -> str:
    path = shutil.which("agy")
    if path:
        return path
    native = Path(os.environ.get("LOCALAPPDATA","")) / "agy/bin/agy.exe"
    return str(native) if native.is_absolute() and native.is_file() else ""


def coding_engines_status() -> dict:
    """Report availability of local OpenCode and Antigravity CLIs."""
    oc = find_opencode_cli()
    ag = find_antigravity_cli()
    lines = [
        f"- OpenCode (`opencode`): {'ready (' + oc + ')' if oc else 'not found on PATH'}",
        f"- Antigravity (`agy`): {'ready (' + ag + ')' if ag else 'not found on PATH (install CLI & run `agy login`)'}",
    ]
    return {
        "ok": bool(oc or ag),
        "opencode": bool(oc),
        "opencode_path": oc,
        "antigravity": bool(ag),
        "antigravity_path": ag,
        "text": "Coding agent engines:\n" + "\n".join(lines),
    }


def run_antigravity_task(prompt: str, cwd: str = ".") -> dict:
    """Run Antigravity CLI (`agy -p`) headlessly. Approval-gated by caller."""
    from .tool_builder import allowed
    if not allowed():
        return {"ok": False, "engine": "antigravity", "detail": "Local-only mode blocks external coding agents."}
    exe = find_antigravity_cli()
    if not exe:
        return {
            "ok": False,
            "engine": "antigravity",
            "detail": "agy CLI not found on PATH. Install Antigravity CLI and run `agy login` once.",
        }
    try:
        r = subprocess.run(
            [exe, "-p", prompt, "--output-format", "text"],
            cwd=str(Path(cwd).expanduser()),
            capture_output=True,
            text=True,
            timeout=900,
            **hidden_subprocess_kwargs(),
        )
        return {
            "ok": r.returncode == 0,
            "engine": "antigravity",
            "output": ((r.stdout or "") + (r.stderr or ""))[:3000],
        }
    except subprocess.TimeoutExpired:
        return {"ok": False, "engine": "antigravity", "detail": "agy run timed out (15 min)"}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "engine": "antigravity", "detail": str(e)[:250]}


def run_dev_task(prompt: str, cwd: str = ".", engine: str = "opencode") -> dict:
    """Run `opencode run` or `agy -p` headlessly. Approval-gated by caller."""
    from .tool_builder import allowed
    if not allowed():
        return {"ok": False, "engine": engine, "detail": "Local-only mode blocks external coding agents."}
    target = (engine or "opencode").strip().lower()
    if target in ("agy", "antigravity"):
        return run_antigravity_task(prompt, cwd=cwd)
    if target == "auto":
        if find_opencode_cli():
            target = "opencode"
        elif find_antigravity_cli():
            return run_antigravity_task(prompt, cwd=cwd)
        else:
            return {
                "ok": False,
                "engine": "auto",
                "detail": "Neither `opencode` nor `agy` CLI was found on PATH.",
            }
    exe = find_opencode_cli()
    if not exe:
        return {"ok": False, "engine": "opencode", "detail": "opencode CLI not found (first-setup installer "
                                       "puts it in data/tools)"}
    try:
        r = subprocess.run([exe, "run", prompt], cwd=str(Path(cwd).expanduser()),
                           capture_output=True, text=True, timeout=900, **hidden_subprocess_kwargs())
        return {"ok": r.returncode == 0, "engine": "opencode",
                "output": ((r.stdout or "") + (r.stderr or ""))[:3000]}
    except subprocess.TimeoutExpired:
        return {"ok": False, "engine": "opencode", "detail": "opencode run timed out (15 min)"}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "engine": "opencode", "detail": str(e)[:250]}


def reverse_triage(path: str) -> dict:
    """First-pass binary triage: format by magic bytes + printable strings.

    Original, dependency-free triage (not a decompiler): identifies PE/ELF/
    Mach-O/PDF/ZIP containers and samples embedded strings for review.
    """
    import re as _re

    p = Path(path).expanduser()
    if not p.is_file():
        return {"ok": False, "detail": f"not found: {p}"}
    data = p.read_bytes()
    head = data[:4]
    kind = "unknown"
    if head[:2] == b"MZ":
        kind = "PE/Windows executable or DLL"
    elif head == b"\x7fELF":
        kind = "ELF executable/shared object"
    elif head in (b"\xfe\xed\xfa\xce", b"\xce\xfa\xed\xfe", b"\xfe\xed\xfa\xcf", b"\xcf\xfa\xed\xfe"):
        kind = "Mach-O binary"
    elif head == b"%PDF":
        kind = "PDF document"
    elif head[:2] == b"PK":
        kind = "ZIP-based package"
    strings = [s.decode("ascii", errors="ignore") for s in _re.findall(rb"[ -~]{5,}", data)]
    seen: list[str] = []
    for s in strings:
        if s not in seen:
            seen.append(s)
        if len(seen) >= 40:
            break
    return {"ok": True, "path": str(p), "kind": kind, "size_bytes": len(data),
            "strings_sample": seen,
            "note": "Triage only (format + strings). Deep reversing needs dedicated tooling."}


def game_check(appid: str) -> dict:
    """Steam store lookup (free public API): name + release info."""
    try:
        r = requests.get("https://store.steampowered.com/api/appdetails",
                         params={"appids": appid}, timeout=25)
        data = (r.json() or {}).get(str(appid), {})
        if not data.get("success"):
            return {"ok": False, "detail": f"no Steam app {appid}"}
        d = data.get("data") or {}
        return {"ok": True, "name": d.get("name"),
                "release": (d.get("release_date") or {}).get("date"),
                "coming_soon": (d.get("release_date") or {}).get("coming_soon"),
                "price": ((d.get("price_overview") or {}).get("final_formatted")
                          or "free or unavailable")}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "detail": str(e)[:200]}


def flight_search(origin: str, dest: str, date: str = "") -> dict:
    """Build a Google Flights search link (no keyed flight API in core)."""
    q = f"flights {origin} to {dest} {date}".strip()
    return {"ok": True, "query": q,
            "url": "https://www.google.com/travel/flights?" + "q=" + quote_plus(q),
            "note": "Live fares need a keyed flight API; this opens the search."}


def bounty_watch(urls: list[str] | None = None) -> dict:
    """Check public bounty/scope pages you list — watching only, no testing."""
    targets = urls or []
    out = []
    for u in targets:
        t0 = time.time()
        try:
            r = requests.get(u, timeout=20, headers={"User-Agent": "ZENO BountyWatch"})
            out.append({"url": u, "ok": r.status_code < 400,
                        "status": r.status_code,
                        "ms": round((time.time() - t0) * 1000)})
        except Exception as e:  # noqa: BLE001
            out.append({"url": u, "ok": False, "detail": str(e)[:120]})
    return {"ok": True, "checked": out,
            "note": "Scope/status watching only. Test nothing outside a published scope."}
