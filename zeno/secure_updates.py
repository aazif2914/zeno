"""Opt-in daily staging. Installation always requires an explicit Inbox decision."""
import hashlib
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import time

import requests

from . import __version__, config
from .actions import ActionResult
from .updater import _REPO

_LIMIT = 512 * 1024**2
_LOCK = threading.Lock()
_RUNNING = set()
_NAME = "ZenoSetup-x64.exe"


def signature(path):
    # Never interpolate a path into PowerShell.
    script = """$ErrorActionPreference='Stop'
$s=Get-AuthenticodeSignature -LiteralPath $env:ZENO_CHECK_FILE
if ($s.Status -ne 'Valid') {exit 1}
$s.SignerCertificate.Thumbprint
(Get-Item -LiteralPath $env:ZENO_CHECK_FILE).VersionInfo.FileVersion"""
    ps = Path(os.environ["SystemRoot"])/"System32/WindowsPowerShell/v1.0/powershell.exe"
    status = subprocess.run([str(ps),"-NoProfile","-NonInteractive","-Command",script],
                            timeout=45,env=dict(os.environ,ZENO_CHECK_FILE=str(path),
                                               PSModulePath=str(ps.parent/"Modules")),
                            capture_output=True,text=True,**config.hidden_subprocess_kwargs())
    lines = status.stdout.strip().splitlines()
    if status.returncode or not lines or not re.fullmatch("[A-F0-9]{40}",lines[0]):
        raise ValueError("Windows couldn't verify the publisher signature.")
    return lines[0], lines[1] if len(lines)>1 else ""


def identity():
    if not getattr(sys,"frozen",False) or sys.platform != "win32":
        raise ValueError("Signed updates require a signed Windows installation. This is a development build.")
    return signature(Path(sys.executable))[0]


def newer(version):
    def parts(v):
        if not re.fullmatch(r"\d{1,5}\.\d{1,5}\.\d{1,5}",v):
            raise ValueError("Unsupported version format.")
        return tuple(map(int,v.split(".")))
    return parts(version) > parts(__version__)


def verify(path, version, digest, publisher):
    if not newer(version) or path.is_symlink() or not 0 < path.stat().st_size <= _LIMIT:
        raise ValueError("Invalid update.")
    with path.open("rb") as f:
        h = hashlib.sha256()
        for block in iter(lambda:f.read(1024*512),b""):
            h.update(block)
    if digest != h.hexdigest():
        raise ValueError("Update checksum mismatch.")
    signer, file_version = signature(path)
    if signer != publisher or file_version not in (version, version+".0"):
        raise ValueError("The signed version or publisher doesn't match.")


def _file(m, digest):
    if not re.fullmatch("[a-f0-9]{64}",digest):
        raise ValueError("Invalid update checksum.")
    return m.db_path.parent / ("update-"+digest+".exe")


def stage(brain):
    from .extensions import enabled
    m = brain.memory
    publisher = identity()
    meta = requests.get("https://api.github.com/repos/"+_REPO+"/releases/latest",timeout=15)
    meta.raise_for_status()
    release = meta.json()
    tag = release["tag_name"]
    version = tag.removeprefix("v")
    if not newer(version):
        return "No newer stable release found."
    url = f"https://github.com/{_REPO}/releases/download/{tag}/{_NAME}"
    asset = next((a for a in release["assets"] if a["browser_download_url"] == url),None)
    if not asset or not 0 < asset["size"] <= _LIMIT or not (asset.get("digest") or "").startswith("sha256:"):
        raise ValueError("No eligible installer with a release checksum.")
    digest = asset["digest"][7:]
    dest = _file(m,digest)
    if dest.exists():
        verify(dest,version,digest,publisher)
    else:
        with tempfile.TemporaryDirectory(dir=dest.parent) as d:
            tmp = Path(d)/_NAME
            with requests.get(url,stream=True,timeout=(8,35)) as r, tmp.open("xb") as f:
                r.raise_for_status()
                for block in r.iter_content(262144):
                    if f.tell()+len(block)>asset["size"]:
                        raise ValueError("Unexpected installer size.")
                    f.write(block)
                if f.tell()!=asset["size"]:
                    raise ValueError("Incomplete installer.")
            verify(tmp,version,digest,publisher)
            tmp.replace(dest)
    with _LOCK:
        if not enabled(m,"updates") or m.automation_paused():
            return "Update review paused."
        prior = m.workspace_items("update_review")
        if prior and prior[0]["value"] == digest:
            return "This update was already submitted for review."
        answer = brain._request_approval("signed_update",f"Launch signed Zeno {version} setup",
                                         {"digest":digest,"version":version})
        m.save_workspace_item("update_review","latest",digest,prior[0]["id"] if prior else "")
    return str(answer)


def launch(m,payload):
    from .extensions import enabled
    try:
        if enabled(m,"updates") and not m.automation_paused():
            path = _file(m,payload["digest"])
            verify(path,payload["version"],payload["digest"],identity())
            subprocess.Popen([str(path)], cwd=str(path.parent))
            return ActionResult("Installer opened. Finish setup in Windows.","partial")
    except Exception:
        pass
    return ActionResult("Update disabled or no longer verified. Setup wasn't started.","failed")


def schedule(brain):
    from .extensions import enabled
    m = brain.memory
    if not getattr(sys,"frozen",False) or not enabled(m,"updates"):
        return
    with _LOCK:
        previous = m.workspace_items("update_check")
        if m.db_path in _RUNNING or (previous and time.time()-previous[0]["saved_at"] < 86400):
            return
        _RUNNING.add(m.db_path)
    def run():
        try:
            try:
                message = stage(brain)
            except Exception:
                message = "Check failed. Open Extensions to retry."
            m.save_workspace_item("update_check","latest",message,previous[0]["id"] if previous else "")
        finally:
            with _LOCK:
                _RUNNING.discard(m.db_path)
    threading.Thread(target=run,name="signed-release-check",daemon=True).start()
