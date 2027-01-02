"""Optional desktop inbox alerts. Retain a mailbox marker and counts, no message contents."""

from __future__ import annotations

import hashlib
import imaplib
import secrets
import time
from datetime import datetime

from . import gmail
from .mail_reader import MailError, _mailbox

INTERVAL = 300


def _account(cfg):
    return hashlib.sha256((cfg["host"] + "\0" + cfg["user"]).encode()).hexdigest()


def _check(cfg, previous):
    if not cfg["user"] or not cfg["password"]:
        raise MailError("Connect Gmail in Apps before enabling inbox alerts.")
    with _mailbox(cfg) as (client, epoch):
        identity = _account(cfg)
        if not previous:
            # UIDNEXT also handles an empty inbox without fetching old mail.
            _, data = client.response("UIDNEXT")
            value = (data or [None])[0]
            if not value or not value.isdigit() or int(value) < 1:
                raise MailError("The mailbox did not provide a reliable starting point.")
            return dict(account=identity, epoch=epoch.decode(), cursor=int(value) - 1, pending=0)
        if identity != previous["account"] or epoch.decode() != previous["epoch"]:
            return {"paused": "Mailbox changed. Enable alerts again for the new mailbox."}
        cursor = previous["cursor"]
        status, data = client.uid("search", None, "UID", f"{cursor+1}:*")
        if status != "OK" or not data or data[0] is None:
            raise MailError("Gmail could not check for new messages.")
        # IMAP ranges may return the last UID even if it is below the lower bound.
        ids = {int(value) for value in data[0].split() if int(value) > cursor}
        return dict(previous, cursor=max(ids, default=cursor), pending=previous["pending"] + len(ids),
                    alert=secrets.token_hex(12) if ids else previous.get("alert"))


def status(memory):
    rev, state = memory.mail_watch()
    hour = datetime.now().hour
    nights = bool(state.get("nights"))
    return dict(
        nights=nights,
        quiet=nights and (hour >= 22 or hour < 8),
        alert=state.get("alert") if state.get("pending") else None,
        enabled=bool(state.get("account")),
        pending=state.get("pending", 0),
        checked=state.get("checked"),
        issue=state.get("paused") or state.get("issue"),
        revision=rev,
        interval=INTERVAL,
    )


def update(memory, action, revision=None):
    rev, state = memory.mail_watch()
    if action == "pause":
        while not memory.save_mail_watch(rev, {}):
            rev, _ = memory.mail_watch()
    elif action in ("nights", "anytime"):
        if not state.get("account"):
            raise MailError("Enable Gmail alerts first.")
        if rev != revision or not memory.save_mail_watch(rev, dict(state, nights=action == "nights")):
            raise MailError("Inbox settings changed. Refresh and try again.")
    elif action == "ack":
        if revision != rev or not state.get("account"):
            raise MailError("Inbox activity changed. Refresh before clearing this alert.")
        if not memory.save_mail_watch(rev, dict(state, pending=0)):
            raise MailError("Another alert arrived. Refresh and review the latest count.")
    elif action in ("enable", "poll"):
        if memory.automation_paused():
            if action == "enable":
                raise MailError("Resume automation in Inbox before enabling inbox alerts.")
            return None
        now = int(time.time())
        active = bool(state.get("account"))
        if action == "enable" and active:
            return status(memory)
        if action == "poll" and (not active or now < state["next"]):
            return None
        cfg = gmail._cfg()
        if active and (_account(cfg) != state["account"] or not cfg["password"]):
            new = {"paused": "Gmail settings changed. Reconnect and enable alerts again."}
        else:
            paused_during = False
            try:
                new = _check(cfg, state if active else None)
            except (OSError, EOFError, ValueError, imaplib.IMAP4.error, MailError) as exc:
                if memory.automation_paused():
                    paused_during = True
                    new = {}
                elif not active:
                    raise MailError(
                        "Could not enable alerts. Check Gmail in Apps and test the connection."
                    ) from exc
                else:
                    failures = min(state.get("failures", 0) + 1, 4)
                    new = dict(
                        state,
                        failures=failures,
                        next=now + min(3600, INTERVAL * 2 ** (failures - 1)),
                        issue="Gmail check failed. Keeping the last successful position and retrying.",
                    )
            else:
                if memory.automation_paused():
                    paused_during = True
                else:
                    after_cfg = gmail._cfg()
                    expected = state["account"] if active else _account(cfg)
                    if _account(after_cfg) != expected or not after_cfg["password"]:
                        if not active:
                            raise MailError("Gmail settings changed while connecting. Check the current status.")
                        new = {"paused": "Gmail settings changed. Reconnect and enable alerts again."}
                    elif new.get("account"):
                        new.update(checked=now, next=now + INTERVAL, failures=0, issue=None)
            if paused_during or memory.automation_paused():
                if action == "enable":
                    raise MailError("Resume automation in Inbox before enabling inbox alerts.")
                return None
        save_state = memory.save_mail_watch(rev, new, require_unpaused=True, return_status=True)
        if save_state == "paused":
            if action == "enable":
                raise MailError("Resume automation in Inbox before enabling inbox alerts.")
            return None
        if save_state != "saved":
            if action == "enable":
                raise MailError("Mail settings changed while connecting. Check the current status.")
            return None
    else:
        raise MailError("Choose enable, pause or acknowledge.")
    return status(memory)
