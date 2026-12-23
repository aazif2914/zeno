"""Approval routing for phone-originated Connect commands.

Flow: phone chat ("open WhatsApp on my phone", control-tier device) ->
memory.request_action("connect_execute", ...) queues a pending approval ->
the PC user approves in the dashboard Approvals UI -> Brain dispatches
kind "connect_execute" -> execute_approved_payload() runs the command on
the phone through the gateway and pushes the outcome back to the phone.

Phone-originated commands always queue for approval in this phase; there
is no auto-approve path. PC-originated commands use the gateway's
dashboard endpoint instead.
"""
from __future__ import annotations

import json

from . import protocol

CONNECT_KIND = "connect_execute"


def execute_approved_payload(gateway, data: dict):
    """Run an approved command payload. Returns (ok, message)."""
    if gateway is None:
        return False, "Connect gateway is not running on the PC."
    device_id = str(data.get("device_id") or "")
    action = str(data.get("action") or "")
    params = data.get("params") if isinstance(data.get("params"), dict) else {}
    if not device_id or not action:
        return False, "Approved phone command was malformed."
    try:
        result = gateway.execute(device_id, action, params,
                                 approval_granted=True, timeout=30)
    except (PermissionError, ValueError, ConnectionError, TimeoutError) as error:
        return False, f"Phone command '{action}' failed: {error}"[:300]
    if result.get("success"):
        message = f"Done on your phone: {action}."
    else:
        detail = str(result.get("error") or "the phone reported an error")[:200]
        message = f"Phone command '{action}' failed: {detail}"
    try:
        gateway.push(device_id, protocol.build("chat_reply", {"text": message}))
    except Exception:
        pass
    return bool(result.get("success")), message


def _default_secret() -> bytes:
    from ..config import DATA_DIR
    from ..confirm import load_or_create_secret

    return load_or_create_secret(DATA_DIR / "confirm-secret")


def make_phone_command_router(memory, gateway, secret: bytes | None = None):
    """Build the chat command_router(device, action, params) -> reply text.

    Each queued approval payload is bound to its row id with an HMAC
    confirmation token (zeno.confirm); Brain's dispatch re-verifies it
    before executing, so a tampered payload cannot run.
    """
    def router(device, action, params) -> str:
        from ..confirm import token_for

        detail = (f"Run '{action}' on paired phone "
                  f"'{device.get('name') or 'Phone'}'?")
        payload = {"device_id": device["id"], "action": action,
                   "params": params or {}}
        executed_now, approval_id = memory.request_action(
            CONNECT_KIND, detail, json.dumps(payload))
        if executed_now:  # small-kind fast path (not used by connect_execute today)
            _ok, message = execute_approved_payload(gateway, payload)
            return message
        if approval_id:
            bound = {**payload,
                     "confirm_token": token_for(secret or _default_secret(),
                                                  CONNECT_KIND, approval_id)}
            try:
                memory.update_approval_payload(approval_id, json.dumps(bound))
            except Exception:
                pass  # dispatch still verifies row status; token is defense-in-depth
        return (f"Waiting for approval on the PC (#{approval_id}). "
                f"Open Approvals in Zeno to allow '{action}' on this phone.")

    return router
