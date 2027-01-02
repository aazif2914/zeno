"""Explicit, reviewed app changes. Resolve before review, validate again before writing."""

from __future__ import annotations

import hashlib
import json
import re
import time

from . import ecommerce, smarthome
from .actions import ActionResult
from .app_reads import Unavailable, clean, require
from .mail_conversation import result
from . import google_workspace

_ORDER = re.compile(
    r"(?:mark|set|change) (?:my )?(?:woocommerce )?order (?:number )?#?([1-9]\d{0,17}) "
    r"(?:(?:status )?(?:as |to )?)?(processing|completed|on[- ]hold)",
    re.I,
)
_DEVICE = re.compile(
    r"(?:switch|turn) (on|off) (?:the |my )?(.{1,80}) (?:in|on|using|with) (home assistant|tuya)", re.I
)


def _stamp(*parts):
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()


def _resolve(app, target, change):
    """Return the exact reviewed fields and a pinned config kept in process only."""
    if app == "woocommerce":
        require(
            re.fullmatch(r"[1-9]\d{0,17}", target) and change in ("processing", "completed", "on-hold"),
            "Check the order number and status.",
        )
        cfg = ecommerce._store_cfg()
        order = ecommerce.woo_request("orders/" + target, config=cfg)
        require(
            isinstance(order, dict) and str(order.get("id")) == target and order.get("status"),
            "I couldn't verify this WooCommerce order.",
        )
        require(
            order["status"] in ("pending", "processing", "on-hold"),
            "That order is no longer pending, processing or on hold. Review it in WooCommerce.",
        )
        require(order["status"] != change, "That order already has the requested status.")
        preview = f"WooCommerce order #{target} · {order['status']} to {change}"
        stamp = _stamp(
            cfg,
            target,
            change,
            order["status"],
            order.get("date_modified_gmt"),
            order.get("total"),
            order.get("currency"),
        )
        return preview, stamp, cfg, target

    require(app in ("smart_home", "tuya") and change in ("on", "off"), "Unknown device operation.")
    if app == "smart_home":
        cfg = smarthome._cfg()
        data = smarthome.list_entities(config=cfg, limit=None)
        require(data.get("ok"), "Home Assistant couldn't list devices. Test the connection in Apps.")
        entries = [
            (e["entity_id"], e["name"], e["state"])
            for e in data["entities"]
            if re.fullmatch(r"(?:light|switch|fan)\.[a-z0-9_]+", e["entity_id"])
        ]
        label = "Home Assistant"
    else:
        from .service_setup import _tuya_entries

        cfg = _tuya_entries()
        entries = [(str(e["id"]), e.get("name") or e["id"], None) for e in cfg]
        label = "Tuya"
    matches = [
        (key, name, state)
        for key, name, state in entries
        if target.casefold() in (str(name).casefold(), key.casefold())
    ]
    require(len(matches) == 1, "I need one exact device name or ID. Check your devices in Apps.")
    key, name, state = matches[0]
    require(state not in ("unavailable", "unknown"), "That device isn't available.")
    require(state != change, "The device already reports that state.")
    return (
        f"{label} · turn {clean(name)} ({clean(key)}) {change}",
        _stamp(cfg, name, key, state, change),
        cfg,
        key,
    )


def _draft(brain, line):
    match = re.fullmatch(
        r"(?:create (?:a )?gmail draft|draft (?:an? )?(?:email|gmail)) to (\S+) "
        r"(?:\| |subject )(.{1,160}?) (?:\| |message )([\s\S]+)",
        line,
        re.I,
    )
    if not match:
        return result(
            "Use ‘draft email to address | subject | message’. I won't send it.",
            "clarify",
            operation="workspace.draft",
        )
    token = google_workspace._token()
    if not token:
        return result(
            "Gmail app passwords only read mail here. Connect Google Workspace in Apps "
            "with Gmail draft access.",
            "failed",
            operation="workspace.draft",
        )
    try:
        draft = google_workspace.checked_draft(dict(to=match[1], subject=match[2], message=match[3]))
    except ValueError as error:
        return result(str(error), "clarify", operation="workspace.draft")
    review = f"Create Gmail draft for {draft['to']} · {draft['subject']}\n{draft['message']}"
    pending = brain._request_approval(
        "google_workspace_draft", review, dict(draft, review=_stamp(token, draft))
    )
    answer = result(
        str(pending) + " The draft will be saved without sending.",
        pending.status,
        operation="workspace.draft",
    )
    answer.approval_id = pending.approval_id
    return answer


_DRAFT = re.compile(r"(?:create (?:a )?gmail draft|draft (?:an? )?(?:email|gmail) to)\b", re.I)


def needs_desktop_review(line):
    return bool(_DRAFT.match(line) or _ORDER.fullmatch(line) or _DEVICE.fullmatch(line))


def propose(brain, text):
    from .app_conversation import normalize

    line = re.sub(r"^(?:(?:can|could|would|will) you |please |zeno[, ]+)+", "", text.strip(), flags=re.I)
    if _DRAFT.match(line):
        return _draft(brain, line)
    line = normalize(line)
    order, device = _ORDER.fullmatch(line), _DEVICE.fullmatch(line)
    if order:
        app, target, change = "woocommerce", order[1], order[2].lower().replace(" ", "-")
    elif device:
        app = "tuya" if device[3].lower() == "tuya" else "smart_home"
        target, change = device[2], device[1].lower()
    else:
        return None
    operation = app + ".review"
    try:
        preview, stamp, _, key = _resolve(app, target, change)
    except Unavailable as error:
        return result(str(error), "clarify", operation=operation)
    except Exception:
        return result(
            "I couldn't verify the current state. Test access in Apps. No change was requested.",
            "failed",
            operation=operation,
        )
    payload = dict(
        app=app, target=target, key=key, change=change, stamp=stamp, expires=int(time.time()) + 900
    )
    pending = brain._request_approval("app_change", preview, payload)
    answer = result(
        preview + "\n" + str(pending), pending.status, operation=operation, spoken=str(pending)
    )
    answer.approval_id = pending.approval_id
    return answer


def execute(data):
    if time.time() >= data["expires"]:
        return ActionResult("The 15-minute review expired. Request the change again.", "failed")
    app, change = data["app"], data["change"]
    try:
        preview, stamp, cfg, key = _resolve(app, data["target"], change)
    except Exception:
        return ActionResult("I couldn't recheck that target. No write attempted.", "failed")
    if data["stamp"] != stamp or key != data["key"]:
        return ActionResult("The account, device or order changed. Request a new review.", "failed")
    try:
        if app == "woocommerce":
            out = ecommerce.woo_request(
                "orders/" + key, method="PUT", payload={"status": change}, config=cfg
            )
            if str(out.get("id")) == key and out.get("status") == change:
                return ActionResult(f"WooCommerce confirmed order #{key} is {change}.", "done")
        elif app == "smart_home":
            out = smarthome.call_service(key, change, config=cfg)
            if out.get("ok"):
                state = smarthome.list_entities(config=cfg, limit=None)
                if any(e["entity_id"] == key and e["state"] == change for e in state["entities"]):
                    return ActionResult(f"Home Assistant reports {key} is {change}.", "done")
        elif app == "tuya":
            out = smarthome.tuya_set(key, change == "on", entries=cfg)
            if out.get("ok"):
                return ActionResult(
                    "Tuya acknowledged the request. The final device state is unverified.", "partial"
                )
    except Exception:
        pass
    return ActionResult("I couldn't confirm the change. Check the app before retrying.", "partial")
