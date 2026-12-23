"""Stage an approved Python plugin for an isolated Windows Sandbox session."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from xml.etree.ElementTree import Element, SubElement, tostring
from zipfile import BadZipFile, ZipFile

from .actions import ActionResult

_RUNTIME_MEMBER = re.compile(r"(?:python(?:w|3[0-9]{0,2})?\.exe|python3[0-9]{0,2}\.(?:dll|zip)"
                             r"|vcruntime140(?:_1)?\.dll|[a-z0-9_]+\.(?:pyd|dll))", re.I)
_LIMIT = 60_000_000
_GUEST = r"C:\ZenoPlugin"


def executable() -> Path | None:
    path = Path(os.getenv("WINDIR", r"C:\Windows")) / "System32" / "WindowsSandbox.exe"
    return path if os.name == "nt" and path.is_file() else None


def _runtime(value: str) -> tuple[Path, str]:
    path = Path(value).expanduser()
    if not path.is_absolute() or path.suffix.lower() != ".zip" or not path.is_file():
        raise ValueError("Select an existing Python embeddable ZIP from python.org.")
    path = path.resolve()
    with path.open("rb") as file:
        data = file.read(_LIMIT + 1)
    if len(data) > _LIMIT:
        raise ValueError("Choose an embeddable Python ZIP smaller than 60 MB.")
    return path, hashlib.sha256(data).hexdigest()


def prepare(memory, key: str, runtime_zip: str) -> dict:
    from .workspace_plugins import script_at

    if not executable():
        raise ValueError("Windows Sandbox is unavailable. Open Microsoft’s setup guide for requirements.")
    item = memory.workspace_item("plugin", key)
    if not item:
        raise ValueError("That plugin is no longer registered.")
    script, digest, _ = script_at(item["value"])
    bundle, bundle_hash = _runtime(runtime_zip)
    detail = (f"Run {item['name']} in Windows Sandbox with networking disabled.\n"
              f"{script}\nScript SHA-256 {digest}\n{bundle}\nRuntime SHA-256 {bundle_hash}")
    _, aid = memory.request_action(
        "sandbox_plugin", detail,
        json.dumps({"id": key, "digest": digest, "runtime": str(bundle), "runtime_hash": bundle_hash}),
    )
    return {"message": f"Approval #{aid} required.", "approval_id": aid}


def _extract(path: Path, destination: Path, digest: str) -> None:
    with path.open("rb") as file:
        data = file.read(_LIMIT + 1)
    if len(data) > _LIMIT or hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("Runtime ZIP changed after approval.")
    from io import BytesIO

    with ZipFile(BytesIO(data)) as bundle:
        members = {}
        for member in bundle.infolist():
            name = member.filename.lower()
            if _RUNTIME_MEMBER.fullmatch(name):
                if name in members:
                    raise ValueError("Duplicate runtime file in the embeddable ZIP.")
                members[name] = member
        stdlib = [name for name in members if re.fullmatch(r"python3[0-9]{1,2}\.zip", name)]
        if ("python.exe" not in members or len(stdlib) != 1 or
                stdlib[0].replace(".zip", ".dll") not in members or
                sum(member.file_size for member in members.values()) > _LIMIT):
            raise ValueError("The ZIP is missing the standard embeddable Python layout.")
        for name, member in members.items():
            (destination / name).write_bytes(bundle.read(member))
        (destination / stdlib[0].replace(".zip", "._pth")).write_text(
            stdlib[0] + "\n.\n", encoding="ascii",
        )


def _configuration(payload: Path) -> bytes:
    root = Element("Configuration")
    for name in ("vGPU", "Networking", "AudioInput", "VideoInput",
                 "PrinterRedirection", "ClipboardRedirection"):
        SubElement(root, name).text = "Disable"
    SubElement(root, "ProtectedClient").text = "Enable"
    sub = SubElement(SubElement(root, "MappedFolders"), "MappedFolder")
    SubElement(sub, "HostFolder").text = str(payload)
    SubElement(sub, "SandboxFolder").text = _GUEST
    SubElement(sub, "ReadOnly").text = "true"
    SubElement(SubElement(root, "LogonCommand"), "Command").text = (
        rf'cmd.exe /k "{_GUEST}\python.exe -I -S {_GUEST}\plugin.py"'
    )
    return tostring(root, encoding="utf-8", xml_declaration=True)


def run(memory, body: dict) -> ActionResult:
    from .workspace_plugins import script_at

    launcher = executable()
    item = memory.workspace_item("plugin", str(body.get("id") or ""))
    if not launcher or not item:
        return ActionResult("Windows Sandbox or the registered plugin is unavailable.", "failed")
    stage = None
    try:
        _, digest, script = script_at(item["value"])
        if digest != body.get("digest"):
            raise ValueError("Plugin changed after review. Request a fresh approval.")
        if not memory.consume_tool_slot("sandbox_plugin", 60):
            raise ValueError("Wait one minute between Windows Sandbox runs.")
        stage = Path(tempfile.mkdtemp(prefix="zeno-sandbox-"))
        payload = stage / "input"
        payload.mkdir()
        _extract(Path(body["runtime"]), payload, body["runtime_hash"])
        (payload / "plugin.py").write_bytes(script)
        config = stage / "ZenoPlugin.wsb"
        config.write_bytes(_configuration(payload))
        subprocess.Popen([str(launcher), str(config)])
    except (ValueError, OSError, KeyError, BadZipFile) as error:
        if stage is not None:
            shutil.rmtree(stage, ignore_errors=True)
        return ActionResult(str(error), "failed")
    return ActionResult("Windows Sandbox launch requested. Check the sandbox window for the script’s result.", "partial")

