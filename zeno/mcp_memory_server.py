"""Bundled MCP shared-memory server (stdio, stdlib only).

Exposes ZenO's local Memory, Second Brain (FTS5), and Brand Profile to any
MCP client (OpenCode, Antigravity, Claude Code, Cursor, etc.) so all your AI
tools share one $0, offline local brain without $5,000 hardware.

Run directly: python -m zeno.mcp_memory_server
Configure in mcp_servers:
  {"name": "zeno-memory", "command": "python", "args": ["-m", "zeno.mcp_memory_server"]}
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from . import config as _cfg
from .brand_profile import load_brand_profile
from .memory import Memory
from .second_brain import SecondBrain
from .security_shield import strip_credentials

TOOLS = [
    {
        "name": "search_memory",
        "description": "Search ZenO's compact saved personal facts (low token footprint).",
        "inputSchema": {
            "type": "object",
            "properties": {"query": {"type": "string"}, "limit": {"type": "integer"}},
            "required": ["query"],
        },
    },
    {
        "name": "search_second_brain",
        "description": "Search ZenO's Second Brain (FTS5) for playbooks, strategies, rules, and notes.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "domain": {"type": "string"},
                "limit": {"type": "integer"},
            },
            "required": ["query"],
        },
    },
    {
        "name": "get_brand_profile",
        "description": "Return the active workspace Brand & Style Profile (org, audience, tone, currency).",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "save_note",
        "description": "Save a new note/rule into ZenO's Second Brain (credentials are automatically redacted).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "domain": {"type": "string"},
                "title": {"type": "string"},
                "content": {"type": "string"},
                "kind": {"type": "string"},
            },
            "required": ["domain", "title", "content"],
        },
    },
]


def _default_data_dir() -> Path:
    try:
        from .profiles import profile_data_dir

        return profile_data_dir()
    except Exception:
        return _cfg.DATA_DIR


def call_tool(name: str, args: dict, *, data_dir: Path | None = None) -> dict:
    """Execute one MCP memory tool safely against ``data_dir``."""
    root = Path(data_dir) if data_dir is not None else _default_data_dir()
    root.mkdir(parents=True, exist_ok=True)
    lim = max(1, min(20, int(args.get("limit") or 6)))

    if name == "search_memory":
        q = str(args.get("query") or "").strip()
        mem = Memory(root / "memory.sqlite")
        try:
            rows = mem.recall(q, limit=lim)
        finally:
            try:
                mem.conn.close()
            except Exception:
                pass
        lines = [strip_credentials(str(r.get("text") or r)) for r in rows]
        return {"content": [{"type": "text", "text": "\n".join(f"- {l}" for l in lines) or "No matching facts."}]}

    if name == "search_second_brain":
        q = str(args.get("query") or "").strip()
        dom = str(args.get("domain") or "").strip() or None
        sb = SecondBrain(root / "second_brain.sqlite")
        rows = sb.recall(q, domain=dom, limit=lim)
        blocks = [
            f"[{r.get('domain')}] {r.get('title')}: {strip_credentials(str(r.get('content') or '')[:500])}"
            for r in rows
        ]
        return {"content": [{"type": "text", "text": "\n\n".join(blocks) or "No matching Second Brain notes."}]}

    if name == "get_brand_profile":
        bp = load_brand_profile(data_dir=root)
        return {"content": [{"type": "text", "text": json.dumps(bp, indent=2)}]}

    if name == "save_note":
        dom = str(args.get("domain") or "general").strip()
        title = strip_credentials(str(args.get("title") or "").strip())[:160]
        content = strip_credentials(str(args.get("content") or "").strip())[:4000]
        kind = str(args.get("kind") or "note").strip()[:40]
        if not title or not content:
            raise ValueError("title and content are required")
        sb = SecondBrain(root / "second_brain.sqlite")
        eid = sb.save(dom, title, content, kind=kind, source="mcp")
        return {"content": [{"type": "text", "text": f"Saved note #{eid} [{dom}] {title}"}]}

    raise ValueError(f"unknown tool {name}")


def main() -> int:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        method, mid, params = msg.get("method"), msg.get("id"), msg.get("params") or {}
        if mid is None:
            continue
        try:
            if method == "initialize":
                result = {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "zeno-memory", "version": "1.0"},
                }
            elif method == "tools/list":
                result = {"tools": TOOLS}
            elif method == "tools/call":
                result = call_tool(str(params.get("name") or ""), params.get("arguments") or {})
            else:
                result = {"error": f"unknown method {method}"}
        except Exception as exc:  # noqa: BLE001
            result = {"content": [{"type": "text", "text": f"error: {exc}"}], "isError": True}
        sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": mid, "result": result}) + "\n")
        sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
