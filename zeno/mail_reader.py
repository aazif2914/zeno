"""Read-only mailbox adapters. Never send mail or return credentials."""

from __future__ import annotations

import base64
import email
import email.errors
from email.utils import parseaddr
import imaplib
import re
from contextlib import contextmanager
from datetime import timedelta
from email import policy

from . import gmail, google_workspace as google
from .private_text import mask_secrets
from .turn_lifecycle import checkpoint


class MailError(Exception):
    """Only user-safe, fixed messages may be raised here."""


def clean(value, limit=180):
    return mask_secrets(" ".join(str(value or "").split()))[:limit]


def preview(message):
    body = message.get_body(preferencelist=("plain",))
    if body is None:
        raise MailError("This message has no plain text preview. Open it in Gmail.")
    return clean(body.get_content(), 1600) or "(Empty message)"


def _bytes(parts):
    for part in parts or []:
        if isinstance(part, tuple) and isinstance(part[1], bytes) and part[1]:
            return part[1]
    raise MailError("A message moved or is unavailable. Refresh the inbox.")


@contextmanager
def _mailbox(cfg):
    client = imaplib.IMAP4_SSL(cfg["host"], timeout=10)
    try:
        client.login(cfg["user"], cfg["password"])
        if client.select("INBOX", readonly=True)[0] != "OK":
            raise MailError("Gmail denied inbox access. Check Gmail in Apps.")
        _, values = client.response("UIDVALIDITY")
        epoch = (values or [None])[0]
        if not epoch or not epoch.isdigit():
            raise MailError("I couldn't verify this mailbox's message IDs. Reconnect Gmail.")
        yield client, epoch
    finally:
        try:
            client.logout()
        except (OSError, imaplib.IMAP4.error):
            pass


_INVOICE_LIMIT = 131072


def _invoice_message(raw):
    if len(raw) > _INVOICE_LIMIT:
        raise MailError("The invoice message is too large to verify here. Review it in Gmail.")
    message = email.message_from_bytes(raw, policy=policy.default)
    if message.defects or any(len(message.get_all(k, [])) != 1 for k in ("From","Subject","Date")):
        raise MailError("I couldn't verify the invoice headers. Review the original in Gmail.")
    return message


def _imap_date(day):
    month = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()[day.month-1]
    return f"{day.day:02}-{month}-{day.year}"


def _imap(cfg, unread, sender, selection, invoice_day=None):
    with _mailbox(cfg) as (client, epoch):
        identity = (cfg["host"], cfg["user"], epoch)
        if selection:
            old, uid = selection
            if old != identity:
                raise MailError(
                    "The mailbox changed. Check your inbox again before selecting a message."
                )
            size = _INVOICE_LIMIT + 1 if invoice_day else 131072
            status, parts = client.uid("fetch", uid, f"(BODY.PEEK[]<0.{size}>)")
            if status != "OK":
                raise MailError("I couldn't retrieve this message. Refresh your inbox.")
            if invoice_day:
                return _invoice_message(_bytes(parts))
            return preview(email.message_from_bytes(_bytes(parts), policy=policy.default))
        criteria = ["UNSEEN" if unread else "ALL"]
        if invoice_day:
            # Broaden the provider search around time-zone boundaries. Recheck
            # the actual message Date locally before using any invoice.
            criteria.extend(["SUBJECT", "invoice", "SENTSINCE", _imap_date(invoice_day-timedelta(days=2)),
                             "SENTBEFORE", _imap_date(invoice_day+timedelta(days=3))])
        if sender:
            criteria.extend(["FROM", '"' + sender + '"'])
        status, data = client.uid("search", None, *criteria)
        if status != "OK" or not data or data[0] is None:
            raise MailError("The inbox search failed. Check the Gmail connection.")
        ids = data[0].split()
        rows = []
        for uid in reversed(ids[-10:]):
            if invoice_day:
                checkpoint()
            if not uid.isdigit():
                raise MailError("Gmail returned an invalid message ID.")
            status, parts = client.uid("fetch", uid, "(BODY.PEEK[HEADER.FIELDS (SUBJECT FROM DATE)])")
            if status != "OK":
                raise MailError("I couldn't read all the selected headers. Refresh your inbox.")
            msg = email.message_from_bytes(_bytes(parts), policy=policy.default)
            rows.append(
                (uid, clean(msg.get("From")), clean(msg.get("Subject")), clean(msg.get("Date")))
            )
        return identity, rows, len(ids) > len(rows)


def _workspace(unread, sender, selection, invoice_day=None):
    url = google._ENDPOINTS["gmail"][0]
    # Freeze the account for this entire operation, even if settings are edited.
    token = google._token()
    if not token:
        raise MailError("Reconnect Google Workspace in Apps.")

    def get(endpoint, **params):
        if invoice_day:
            checkpoint()
        if invoice_day and params.get("format") == "raw":
            # Base64 plus a small allowance for JSON, labels and the ID.
            try:
                return google._request("GET", endpoint, access_token=token, params=params,
                                       response_limit=4 * ((_INVOICE_LIMIT + 2)//3) + 4096)
            except google.ResponseTooLarge:
                raise MailError("The original invoice is too large. Review it in Gmail.") from None
        return google._request("GET", endpoint, access_token=token, params=params)

    identity = get(url.rsplit("/", 1)[0] + "/profile").get("emailAddress")
    if not identity:
        raise MailError("I couldn't verify which Google mailbox is active.")
    if selection:
        old, mid = selection
        if old != identity:
            raise MailError("Google accounts changed. Check the inbox again first.")
        if invoice_day:
            item = get(url + "/" + mid, format="raw", fields="id,raw,labelIds")
        else:
            item = get(url + "/" + mid, format="full", fields="id,snippet,labelIds")
        if item.get("id") != mid or "INBOX" not in item.get("labelIds", []):
            raise MailError("This message is no longer in the inbox. Refresh your messages.")
        if invoice_day:
            encoded = item.get("raw","")
            if not encoded or len(encoded) > 4 * ((_INVOICE_LIMIT + 2)//3):
                raise MailError("The original invoice is missing or too large. Review it in Gmail.")
            return _invoice_message(base64.b64decode(encoded + "="*(-len(encoded)%4),altchars=b"-_",validate=True))
        return clean(item.get("snippet"), 1000) or "(No preview available)"
    params = dict(labelIds=["INBOX"] + (["UNREAD"] if unread else []), maxResults=10)
    if sender:
        params["q"] = 'from:"' + sender + '"'
    if invoice_day:
        start = (invoice_day-timedelta(days=2)).strftime("%Y/%m/%d")
        end = (invoice_day+timedelta(days=3)).strftime("%Y/%m/%d")
        params["q"] = f'from:"{sender}" subject:invoice after:{start} before:{end}'
    listing = get(url, **params)
    if not isinstance(listing, dict) or not any(
        k in listing for k in ("messages", "resultSizeEstimate")
    ):
        raise MailError("Google returned an incomplete inbox result.")
    rows = []
    for item in listing.get("messages", []):
        mid = item["id"]
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,120}", mid):
            raise MailError("Google returned an invalid message ID.")
        data = get(url + "/" + mid, format="metadata", metadataHeaders=["From", "Subject", "Date"])
        fields = {h["name"].lower(): clean(h["value"]) for h in data["payload"]["headers"]}
        rows.append((mid, fields.get("from"), fields.get("subject"), fields.get("date")))
    return identity, rows, bool(listing.get("nextPageToken"))


def order_address(order_id):
    """Only an explicit order lookup may pass a billing address to the owner's mailbox search."""
    from . import ecommerce
    if not re.fullmatch(r"[1-9]\d{0,17}", order_id) or not ecommerce.store_connection()["configured"]:
        raise MailError("Connect WooCommerce in Apps and provide the numeric order ID.")
    try:
        order = ecommerce.woo_request("orders/" + order_id)
        if str(order["id"]) != order_id:
            raise ValueError()
        address = order["billing"]["email"].strip()
    except Exception:
        raise MailError("I couldn't verify the order and billing address. Check WooCommerce access.") from None
    if not re.fullmatch(r"[A-Za-z0-9_.+'-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", address) or len(address) > 80:
        raise MailError("That order needs a single valid billing address. I didn't search your inbox.")
    return address


def exact_sender(rows, address):
    # A provider's FROM search can also match display names or substrings.
    return [row for row in rows if parseaddr(row[1] or "")[1].casefold() == address.casefold()]


def read(source, unread=False, sender="", selection=None, *, invoice_day=None):
    if sender and not re.fullmatch(r"[A-Za-z0-9_.+@'-][A-Za-z0-9_.+@' -]{0,79}", sender):
        raise MailError("Use a simple sender name or email address.")
    try:
        if source == "workspace":
            return _workspace(unread, sender, selection, invoice_day)
        cfg = gmail._cfg()
        if not cfg["user"] or not cfg["password"]:
            raise MailError("Open Apps, choose Gmail and connect your account first.")
        return _imap(cfg, unread, sender, selection, invoice_day)
    except imaplib.IMAP4.abort:
        raise MailError("The mail connection closed. Retry the inbox check.") from None
    except imaplib.IMAP4.error:
        raise MailError(
            "Gmail rejected the request. Check access in Apps and test the connection."
        ) from None
    except (OSError, EOFError):
        raise MailError("I couldn't reach the mail service. Check your connection and retry.") from None
    except (ValueError, LookupError, AttributeError, TypeError, email.errors.MessageError):
        raise MailError(
            "I couldn't verify the mail result. Check account permissions in Apps."
        ) from None
