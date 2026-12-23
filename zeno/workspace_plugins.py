"""Manually installed, reviewed Python plugins executed outside the Zeno process."""
from __future__ import annotations
import hashlib
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from .actions import ActionResult
from .studio import label

MAX_SCRIPT = 262144


def script_at(value) -> tuple[Path, str, bytes]:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Enter the path to a trusted Python script.")
    path = Path(value).expanduser()
    if not path.is_absolute() or path.suffix.lower() != ".py" or not path.is_file():
        raise ValueError("Choose an existing Python source file ending in .py.")
    path = path.resolve()
    with path.open("rb") as file:
        data = file.read(MAX_SCRIPT + 1)
    if not data or len(data) > MAX_SCRIPT:
        raise ValueError("Plugins must contain between 1 byte and 256 KB of Python source.")
    return path, hashlib.sha256(data).hexdigest(), data


def install(memory, body):
    path, digest, _ = script_at(body.get("path"))
    item = memory.save_workspace_item("plugin", label(body.get("name")), str(path))
    return {"item": item, "digest": digest}


def prepare(memory, id: str):
    import json

    plugin = memory.workspace_item("plugin", id)
    if plugin is None:
        raise ValueError("That plugin is no longer registered.")
    path, digest, _ = script_at(plugin["value"])
    _, approval = memory.request_action(
        "workspace_plugin", f"Run trusted Python plugin {plugin['name']} as your Windows user.\n{path}\nSHA-256 {digest}",
        json.dumps({"id": id, "digest": digest}),
    )
    return {"message": f"Approval #{approval} required.", "approval_id": approval}


def run(memory, body) -> ActionResult:
    plugin = memory.workspace_item("plugin", str(body.get("id") or ""))
    if plugin is None:
        return ActionResult("Plugin was removed before execution.", "failed")
    try:
        _, digest, source = script_at(plugin["value"])
        if digest != body.get("digest"):
            return ActionResult("Plugin changed after review. Request a fresh approval.", "failed")
        if not memory.consume_tool_slot("trusted_plugin", 15):
            return ActionResult("Wait at least 15 seconds between trusted plugin runs.", "failed")
        if getattr(sys, "frozen", False):
            launcher = Path(os.environ.get("WINDIR", r"C:\Windows")) / "py.exe"
            if not launcher.is_file():
                return ActionResult("Install the Windows Python launcher to run plugins.", "failed")
            argv = [str(launcher), "-3"]
        else:
            argv = [sys.executable]
        allowed_env = {key: os.environ[key] for key in ("WINDIR", "SYSTEMROOT", "TEMP", "TMP") if key in os.environ}
        with tempfile.TemporaryDirectory(prefix="zeno-plugin-") as temp:
            path = Path(temp) / "plugin.py"
            path.write_bytes(source)
            with tempfile.TemporaryFile() as output:
                result = subprocess.run(argv + ["-I", "-S", str(path)], cwd=temp, env=allowed_env,
                                        stdin=subprocess.DEVNULL, stdout=output, stderr=output,
                                        timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                output.seek(0)
                text = output.read(4000).decode("utf-8", errors="replace").strip()
    except subprocess.TimeoutExpired:
        return ActionResult("Plugin exceeded the 20-second limit.", "failed")
    except (ValueError, OSError) as error:
        return ActionResult(str(error), "failed")
    # Execution output can include arbitrary strings. Keep it out of the assistant context.
    return ActionResult(f"Plugin exited with code {result.returncode}." + (" It produced output." if text else ""),
                        "done" if result.returncode == 0 else "failed")
