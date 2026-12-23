"""Unforgeable confirmation tokens for gated actions.

A confirmation string coming back through a model/tool argument ("yes",
"confirmed": true) proves nothing — the caller can simply say it. This
module binds execution to a human-approved database row instead:

    approval_id, token = issue(memory, secret, kind, detail, payload)
    # human approves approval_id in the dashboard (status -> approved)
    payload = consume(memory, secret, token)   # None unless approved
    ...execute payload...
    memory.finish_approval(approval_id, status, output)

The token is HMAC(secret, "kind:approval_id") — unguessable without the
secret, useless without the human approval row, and single-use because
consume() claims the row (approved -> executing) atomically.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from pathlib import Path


def load_or_create_secret(path: Path) -> bytes:
    """Persist a random HMAC secret (hex on disk, next to Zeno's data)."""
    try:
        existing = path.read_text(encoding="utf-8").strip()
        return bytes.fromhex(existing)
    except (OSError, ValueError):
        pass
    secret = secrets.token_bytes(32)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(secret.hex(), encoding="utf-8")
    tmp.replace(path)
    return secret


def _token(secret: bytes, kind: str, approval_id: int) -> str:
    mac = hmac.new(secret, f"{kind}:{approval_id}".encode("utf-8"), hashlib.sha256)
    return f"{approval_id}.{mac.hexdigest()}"


def token_for(secret: bytes, kind: str, approval_id: int) -> str:
    """The token for an existing approval row (see issue())."""
    return _token(secret, kind, approval_id)


def issue(memory, secret: bytes, kind: str, detail: str, payload: dict):
    """Queue an approval row and return (approval_id, unforgeable token)."""
    _executed_now, approval_id = memory.request_action(
        kind, detail, json.dumps(payload or {}))
    if not approval_id:
        raise ValueError("confirmation kind executed immediately; token not issued")
    return approval_id, _token(secret, kind, approval_id)


def verify(memory, secret: bytes, kind: str, token: str) -> int | None:
    """Return the approval_id iff the token is genuine for an existing row."""
    try:
        id_part, mac = str(token or "").split(".", 1)
        approval_id = int(id_part)
    except (ValueError, AttributeError):
        return None
    expected = hmac.new(secret, f"{kind}:{approval_id}".encode("utf-8"),
                        hashlib.sha256).hexdigest()
    if not hmac.compare_digest(mac, expected):
        return None
    if memory.get_approval(approval_id) is None:
        return None
    return approval_id


def consume(memory, secret: bytes, kind: str, token: str) -> dict | None:
    """Verify + atomically claim an approved row. Returns payload or None.

    The caller owns execution and must call memory.finish_approval(...)
    afterwards. A second consume of the same token always fails.
    """
    approval_id = verify(memory, secret, kind, token)
    if approval_id is None:
        return None
    row = memory.claim_approval(approval_id)  # approved -> executing, else None
    if row is None:
        return None
    try:
        return json.loads(row["payload"] or "{}")
    except ValueError:
        return {}
