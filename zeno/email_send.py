"""Approval-gated outbound SMTP email sender (stdlib only, zero extra deps).

Requires ``ZENO_SMTP_HOST``, ``ZENO_SMTP_USER``, and ``ZENO_SMTP_PASS`` in the
environment (optional: ``ZENO_SMTP_PORT`` defaulting to ``587``,
``ZENO_SMTP_FROM`` defaulting to ``ZENO_SMTP_USER``). Never sends without
explicit caller approval, and never fakes success when unconfigured.
"""
from __future__ import annotations

import os
import re
import smtplib
import ssl
from email.message import EmailMessage
from pathlib import Path

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def smtp_configured() -> bool:
    return bool(
        os.environ.get("ZENO_SMTP_HOST", "").strip()
        and os.environ.get("ZENO_SMTP_USER", "").strip()
        and os.environ.get("ZENO_SMTP_PASS", "").strip()
    )


def validate_email(addr: str) -> str:
    cleaned = (addr or "").strip()
    if not _EMAIL_RE.match(cleaned):
        raise ValueError("Please provide a valid recipient email address.")
    return cleaned


def send_email_smtp(
    to_addr: str,
    subject: str,
    body: str,
    *,
    attachment_path: str | Path | None = None,
    timeout: float = 15.0,
) -> dict:
    """Send a plain-text email (with optional attachment) over TLS SMTP."""
    recipient = validate_email(to_addr)
    subj = (subject or "").strip()[:200]
    text = (body or "").strip()
    if not subj:
        raise ValueError("Email subject is required.")
    if not text:
        raise ValueError("Email body is required.")

    if not smtp_configured():
        return {
            "ok": False,
            "mode": "dry_run",
            "detail": (
                "SMTP credentials are not configured. Set ZENO_SMTP_HOST, "
                "ZENO_SMTP_USER, and ZENO_SMTP_PASS (optional: ZENO_SMTP_PORT, ZENO_SMTP_FROM)."
            ),
        }

    host = os.environ["ZENO_SMTP_HOST"].strip()
    user = os.environ["ZENO_SMTP_USER"].strip()
    password = os.environ["ZENO_SMTP_PASS"].strip()
    sender = os.environ.get("ZENO_SMTP_FROM", user).strip() or user
    try:
        port = int(os.environ.get("ZENO_SMTP_PORT", "587").strip() or "587")
    except ValueError:
        port = 587

    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = recipient
    msg["Subject"] = subj
    try:
        from .brand_profile import load_brand_profile

        sig = str(load_brand_profile().get("signature") or "").strip()
        if sig and sig not in text:
            text = f"{text}\n\n--\n{sig}"
    except Exception:
        pass
    msg.set_content(text)

    if attachment_path:
        p = Path(attachment_path)
        if p.is_file():
            subtype = "html" if p.suffix.lower() in (".html", ".htm") else "octet-stream"
            msg.add_attachment(
                p.read_bytes(),
                maintype="text" if subtype == "html" else "application",
                subtype=subtype,
                filename=p.name,
            )

    try:
        ctx = ssl.create_default_context()
        if port == 465:
            with smtplib.SMTP_SSL(host, port, timeout=timeout, context=ctx) as server:
                server.login(user, password)
                server.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=timeout) as server:
                server.starttls(context=ctx)
                server.login(user, password)
                server.send_message(msg)
        return {
            "ok": True,
            "mode": "smtp",
            "to": recipient,
            "subject": subj,
            "text": f"Email sent to {recipient} — \"{subj}\".",
        }
    except Exception as exc:
        return {"ok": False, "mode": "smtp", "detail": str(exc)[:240]}
