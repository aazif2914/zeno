"""Bundled MCP files server (stdio, stdlib only).

Exposes read_file and list_dir tools scoped to the ZENO project root.
Run directly: python -m zeno.mcp_files_server
Configure in config.json mcp_servers:
  {"name": "files", "command": "python", "args": ["-m", "zeno.mcp_files_server"]}
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

TOOLS = [
    {"name": "read_file", "description": "Read a text file under the project root (max 8000 chars).",
     "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}},
    {"name": "list_dir", "description": "List entries of a directory under the project root.",
     "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}}}},
]


def _safe(path_str: str) -> Path:
    from .security_shield import is_secret_path

    p = (ROOT / (path_str or ".")).resolve()
    if ROOT not in p.parents and p != ROOT:
        raise ValueError("path escapes the project root")
    if is_secret_path(p):
        raise ValueError("access to credential/secret files is blocked")
    return p


def _call(name: str, args: dict) -> dict:
    if name == "read_file":
        p = _safe(str(args.get("path") or ""))
        text = p.read_text(encoding="utf-8", errors="replace")[:8000] if p.is_file() else ""
        return {"content": [{"type": "text", "text": text or f"not a file: {p}"}]}
    if name == "list_dir":
        p = _safe(str(args.get("path") or "."))
        entries = sorted(e.name for e in p.iterdir()) if p.is_dir() else []
        return {"content": [{"type": "text", "text": "\n".join(entries)}]}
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
            continue  # notification
        try:
            if method == "initialize":
                result = {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}},
                          "serverInfo": {"name": "zeno-files", "version": "1.0"}}
            elif method == "tools/list":
                result = {"tools": TOOLS}
            elif method == "tools/call":
                result = _call(str(params.get("name") or ""), params.get("arguments") or {})
            else:
                result = {"error": f"unknown method {method}"}
        except Exception as e:  # noqa: BLE001
            result = {"content": [{"type": "text", "text": f"error: {e}"}], "isError": True}
        sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": mid, "result": result}) + "\n")
        sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
