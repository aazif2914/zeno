"""Verified patch application: write → test → rollback on failure.

The safe version of self-healing: a proposed file change is applied through
the undoable workstation writer (previous content backed up), the caller's
test command must pass, and any failure restores the snapshot taken here —
by content, not by popping the shared undo stack (whose top entry may no
longer be ours if anything else recorded an action during the test run).
Nothing here executes unreviewed model code directly — callers decide what
patch text is eligible; this primitive only guarantees atomicity + proof.
"""
from __future__ import annotations

import subprocess
from pathlib import Path


def apply_verified_patch(path: str, new_content, test_argv: list[str], *,
                         timeout: float = 180.0) -> dict:
    from .workstation import undoable_write

    if not test_argv:
        return {"ok": False, "detail": "a test command is required to verify the patch"}
    target = Path(str(path))
    try:
        existed = target.is_file()
        previous = target.read_bytes() if existed else None
    except OSError as error:
        return {"ok": False, "detail": f"cannot snapshot current file: {error}"}

    def restore() -> bool:
        try:
            if existed:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(previous or b"")
            else:
                target.unlink(missing_ok=True)
            return True
        except OSError:
            return False

    try:
        written = undoable_write(str(path), new_content)
    except Exception as error:  # noqa: BLE001 - partial writes must not strand corrupt content
        return {"ok": False, "rolled_back": restore(),
                "detail": f"patch write failed and was rolled back: {str(error)[:200]}"}
    if not written.get("ok"):
        return {"ok": False, "detail": f"patch write failed: {written.get('detail')}"}
    try:
        proc = subprocess.run(list(test_argv), capture_output=True, text=True,
                              timeout=timeout)
        output = ((proc.stdout or "") + (proc.stderr or ""))[-2000:]
        passed = proc.returncode == 0
    except (OSError, subprocess.SubprocessError) as error:
        output = str(error)[:500]
        passed = False
    if passed:
        return {"ok": True, "detail": f"patched and verified: {path}",
                "verified": bool(written.get("verified")), "test_output": output}
    return {"ok": False, "rolled_back": restore(),
            "detail": f"patch failed verification and was rolled back: {path}",
            "test_output": output}
