"""Page-linked Instagram conversations and reviewed replies to recent inbound messages."""

from __future__ import annotations

from datetime import datetime
import json
import re
import time

import requests

from . import meta_api
from .actions import ActionResult
from .app_changes import _stamp
from .mail_conversation import result
from .private_text import mask_secrets


def _cfg() -> tuple[str, str]:
    return meta_api.resolve_key("meta"), meta_api._ig_user_id()


def list_conversations(limit: int = 10) -> dict:
    token, ig_id = _cfg()
    if not token or not ig_id:
        return {"ok": False, "detail": "Add your linked Page token and Instagram account ID in Apps."}
    try:
        page = _linked_page(token, ig_id)
        r = requests.get(
            meta_api._url(f"/{page}/conversations"),
            params={
                "platform": "instagram",
                "fields": "participants,updated_time",
                "limit": max(1, min(int(limit), 10)),
            },
            headers={"Authorization": "Bearer " + token},
            timeout=12,
            allow_redirects=False,
        )
        if r.status_code in (401, 403):
            return {
                "ok": False,
                "detail": "Check Instagram messaging permission in Meta. Profile access is separate.",
            }
        data = r.json()
        if r.status_code != 200 or not isinstance(data.get("data"), list):
            raise ValueError()
        rows = data["data"][:10]
    except MessagingError as error:
        return {"ok": False, "detail": str(error)}
    except Exception:
        return {
            "ok": False,
            "detail": "Instagram conversations unavailable. Check messaging access in Apps.",
        }
    conversations = []
    for row in rows:
        names = [
            p.get("username") or p.get("name") or "?"
            for p in ((row.get("participants") or {}).get("data") or [])
        ]
        conversations.append(
            {"id": row.get("id"), "participants": names, "updated_time": row.get("updated_time")}
        )
    return {
        "ok": True,
        "conversations": conversations,
        "more": bool((data.get("paging") or {}).get("next")),
        "account": _stamp(token, ig_id),
    }


class MessagingError(Exception):
    pass


def is_private_command(line):
    return bool(
        re.match(
            r"(?:(?:read|open|show|check) (?:my )?(?:instagram|ig) (?:conversation|thread|dm|message)\b|(?:reply|respond|send a reply) (?:to |on )?(?:instagram|ig)\b|(?:ig|instagram) (?:reply|dm |message ))",
            line,
            re.I,
        )
    )


def _get(token, path, fields):
    r = requests.get(
        meta_api._url(path),
        params={"fields": fields},
        headers={"Authorization": "Bearer " + token},
        timeout=(4, 12),
        allow_redirects=False,
    )
    if r.status_code != 200:
        raise MessagingError("Check the linked Page token and Instagram messaging permissions in Apps.")
    data = r.json()
    if not isinstance(data, dict) or "error" in data:
        raise MessagingError("Meta could not verify this conversation.")
    return data


def _linked_page(token, ig):
    page = _get(token, "/me", "id,instagram_business_account{id}")
    if (
        str(page.get("instagram_business_account", {}).get("id")) != ig
        or not str(page.get("id", "")).isdigit()
    ):
        raise MessagingError("This Page token does not match the Instagram account in Apps.")
    return str(page["id"])


def _messages(account, thread):
    token, ig = _cfg()
    if not token or not ig or account != _stamp(token, ig):
        raise MessagingError("The Instagram connection changed. List conversations again.")
    if not re.fullmatch(r"[a-zA-Z0-9_=-]{1,512}", thread):
        raise MessagingError("Invalid conversation reference. Refresh Instagram conversations.")
    page = _linked_page(token, ig)
    data = _get(token, "/" + thread, "id,messages.limit(10){id,created_time,from,to,message}")
    if data["id"] != thread:
        raise MessagingError("The Instagram conversation changed. Refresh the list.")
    messages = data["messages"]["data"][:10]
    if not messages:
        raise MessagingError("No readable messages. Check this thread in Instagram.")
    peers = set()
    parsed = []
    for row in messages:
        sender = str(row["from"]["id"])
        recipients = row["to"]["data"]
        if len(recipients) != 1 or not row.get("id"):
            raise MessagingError("Open group or incomplete conversations directly in Instagram.")
        dest = str(recipients[0]["id"])
        if ig not in (sender, dest) or dest == sender or not dest.isdecimal() or not sender.isdecimal():
            raise MessagingError("The Instagram account and recipient could not be verified.")
        peers.add(sender if dest == ig else dest)
        when = datetime.fromisoformat(row["created_time"].replace("Z", "+00:00"))
        if when.tzinfo is None:
            raise MessagingError("Message time unavailable. Check Instagram.")
        parsed.append((when.timestamp(), row))
    if len(peers) != 1 or any(a[0] < b[0] for a, b in zip(parsed, parsed[1:])):
        raise MessagingError("Recipient or message order is uncertain. Check Instagram.")
    return token, ig, page, peers.pop(), parsed


def _inbound(ig, peer, messages):
    stamp, row = messages[0]
    if str(row["from"]["id"]) != peer or not 0 <= time.time() - stamp < 86400:
        raise MessagingError(
            "Only a new incoming message from the past 24 hours can receive a reply here."
        )
    if len(messages) > 1 and messages[1][0] == stamp:
        raise MessagingError("Several messages arrived together. Reply in Instagram.")
    return _stamp(ig, peer, row)


def _queue(memory, detail, payload):
    with memory._lock, memory.conn as db:
        db.execute("BEGIN IMMEDIATE")
        for row in db.execute(
            "SELECT id,status,payload FROM approvals WHERE kind='instagram_reply' AND status NOT IN ('denied','failed','expired','superseded')"
        ):
            prior = json.loads(row["payload"])
            if prior["case"] != payload["case"]:
                continue
            if row["status"] == "pending" and prior["expires"] <= time.time():
                db.execute("UPDATE approvals SET status='expired' WHERE id=?", (row["id"],))
                continue
            if row["status"] == "pending" and prior["text"] == payload["text"]:
                return row["id"]
            raise MessagingError(
                "A reply already exists for this message. Check Inbox and Instagram before continuing."
            )
        return db.execute(
            "INSERT INTO approvals(kind,detail,payload,created_at) VALUES('instagram_reply',?,?,?)",
            (detail, json.dumps(payload), time.time()),
        ).lastrowid


def handle(brain, text, references):
    """References come from the original, thread-local result order, never a new list."""
    line = re.sub(
        r"^(?:(?:can|could|would|will) you |please |zeno[, ]+)+", "", text.strip(), flags=re.I
    )
    read = re.fullmatch(
        r"(?:read|open|show|check) (?:my )?(?:instagram|ig) (?:conversation|thread|message|dm) (?:number )?#?(\d{1,2}|one|two|three)[.!?]?",
        line,
        re.I,
    )
    reply = re.fullmatch(
        r"(?:reply (?:to |on )?(?:instagram|ig)|(?:instagram|ig) reply) (?:conversation |thread )?#?(\d{1,2}|one|two|three)(?:\s*\|\s*| saying )(.+)",
        line,
        re.I | re.S,
    )
    if not read and not reply:
        return result(
            "Use Read Instagram conversation 1 or Reply to Instagram 1 saying Thanks for asking.",
            "clarify",
            operation="instagram.messages",
        )
    number = (read or reply)[1].lower()
    index = int({"one": "1", "two": "2", "three": "3"}.get(number, number))
    if not 1 <= index <= len(references):
        return result(
            "Say Show Instagram conversations first, then choose one of the listed numbers.",
            "clarify",
            operation="instagram.messages",
        )
    account, thread = references[index - 1]
    try:
        token, ig, page, peer, messages = _messages(account, thread)
        if read:
            lines = []
            for stamp, row in messages:
                label = (
                    "You"
                    if str(row["from"]["id"]) == ig
                    else str(row["from"].get("username") or "Customer")
                )
                body = mask_secrets(
                    " ".join(str(row.get("message") or "[Media or unavailable text]").split())
                )[:800]
                lines.append(
                    f"{datetime.fromtimestamp(stamp):%d %b %H:%M} · {mask_secrets(label)} · {body}"
                )
            summary = f"Showing {len(lines)} recent Instagram messages privately, newest first."
            return result(
                "\n".join([summary, *lines]),
                spoken=summary,
                operation="instagram.messages",
                count=len(lines),
            )
        body = reply[2].strip()
        if not body or len(body.encode()) > 1000 or mask_secrets(body) != body or token in body:
            raise MessagingError("Enter a short reply without credentials.")
        latest = _inbound(ig, peer, messages)
        incoming = messages[0][1]
        label = mask_secrets(" ".join(str(incoming["from"].get("username") or "Customer").split()))[:70]
        detail = f"Instagram · send to {label} (ID ending {peer[-4:]})\nYour reply\n{body}"
        data = dict(
            account=account,
            thread=thread,
            recipient=peer,
            text=body,
            latest=latest,
            page=page,
            case=_stamp(ig, thread, peer, incoming["id"]),
            expires=int(time.time()) + 900,
        )
        aid = _queue(brain.memory, detail, data)
        msg = f"Approval #{aid} required. Review the Instagram reply in Inbox within 15 minutes."
        answer = result(msg, "waiting_approval", operation="instagram.reply")
        answer.approval_id = aid
        return answer
    except MessagingError as exc:
        return result(str(exc), "failed", operation="instagram.messages")
    except Exception:
        return result(
            "Instagram messages unavailable. Check the linked Page and messaging access in Apps.",
            "failed",
            operation="instagram.messages",
        )


def execute(data):
    try:
        if time.time() >= data["expires"]:
            raise MessagingError("This reply expired. Refresh Instagram conversations.")
        token, ig, page, peer, messages = _messages(data["account"], data["thread"])
        if (
            peer != data["recipient"]
            or page != data["page"]
            or _inbound(ig, peer, messages) != data["latest"]
            or _cfg() != (token, ig)
            or time.time() >= data["expires"]
        ):
            raise MessagingError("Instagram changed after review. No reply was sent.")
    except MessagingError as exc:
        return ActionResult(str(exc), "failed")
    except Exception:
        return ActionResult("Couldn't recheck this conversation. No reply was sent.", "failed")
    try:
        response = requests.post(
            meta_api._url(f"/{page}/messages"),
            headers={"Authorization": "Bearer " + token},
            json={"recipient": {"id": peer}, "message": {"text": data["text"]}},
            timeout=(4, 12),
            allow_redirects=False,
        )
        if response.status_code in (400, 401, 403):
            return ActionResult(
                "Meta rejected this reply. Check messaging access and the response window.", "failed"
            )
        receipt = response.json()
        mid = receipt.get("message_id")
        if (
            response.status_code == 200
            and isinstance(mid, str)
            and mid.strip()
            and "error" not in receipt
            and str(receipt.get("recipient_id")) == peer
        ):
            return ActionResult(
                "Instagram accepted the reply. Message ID " + mask_secrets(mid)[:180], "done"
            )
    except Exception:
        pass
    return ActionResult(
        "Instagram did not confirm the reply. Check the conversation before retrying.", "partial"
    )
