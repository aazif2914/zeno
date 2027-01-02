"""Gmail/IMAP inbox reading (stdlib imaplib) + SMTP sending via phone.py.

Config: `gmail` block in config/config.json
({"imap_host": "imap.gmail.com", "username": ..., "password": app-password})
or GMAIL_USER/GMAIL_PASS env vars. Read-only inbox listing; sending stays
in phone.send_email (SMTP block) so channels keep one path.
"""
from __future__ import annotations

import email
import imaplib
import os

from .config import load_settings


def _cfg() -> dict:
    cfg = load_settings().get("gmail") or {}
    return {
        "host": cfg.get("imap_host") or os.environ.get("IMAP_HOST") or "imap.gmail.com",
        "user": cfg.get("username") or os.environ.get("GMAIL_USER") or "",
        "password": cfg.get("password") or os.environ.get("GMAIL_PASS") or "",
    }


def gmail_status() -> dict:
    cfg = _cfg()
    return {"configured": bool(cfg["user"] and cfg["password"]), "host": cfg["host"],
            "detail": "IMAP configured" if cfg["user"] and cfg["password"]
                      else "not configured — set gmail.username/password (app password) in config/config.json"}


def inbox(limit: int = 10) -> dict:
    cfg = _cfg()
    if not (cfg["user"] and cfg["password"]):
        return {"ok": False, "detail": gmail_status()["detail"]}
    mail = None
    try:
        mail = imaplib.IMAP4_SSL(cfg["host"], timeout=10)
        mail.login(cfg["user"], cfg["password"])
        selected, _ = mail.select("INBOX", readonly=True)
        if selected != "OK":
            return {"ok": False, "detail": "IMAP authorization failed for INBOX."}
        searched, data = mail.search(None, "ALL")
        if searched != "OK":
            return {"ok": False, "detail": "IMAP could not read the inbox."}
        ids = (data[0].split() if data and data[0] else [])[-max(1, int(limit)):]
        messages = []
        for mid in reversed(ids):
            fetched_status, fetched = mail.fetch(mid, "(BODY.PEEK[HEADER.FIELDS (SUBJECT FROM DATE)])")
            if fetched_status != "OK":
                return {"ok": False, "detail": "IMAP could not read message headers."}
            raw = b""
            for part in fetched or []:
                if isinstance(part, tuple):
                    raw += part[1] or b""
            parsed = email.message_from_bytes(raw)
            messages.append({"from": parsed.get("From", ""), "subject": parsed.get("Subject", ""),
                             "date": parsed.get("Date", "")})
        return {"ok": True, "messages": messages}
    except imaplib.IMAP4.error:
        return {"ok": False, "detail": "IMAP authentication failed. Check Gmail access."}
    except Exception:
        return {"ok": False, "detail": "IMAP failed. Check your connection."}
    finally:
        try:
            if mail is not None:
                mail.logout()
        except Exception:
            pass
