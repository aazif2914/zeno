"""Read-only supplier invoice comparisons against local purchase orders."""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from email.utils import parseaddr, parsedate_to_datetime
import re

from . import gmail, google_workspace, mail_reader, suppliers
from .mail_reader import MailError
from .private_text import mask_secrets
from .turn_lifecycle import checkpoint

# Keep this route distinct from recording a supplier bill and importing a customer invoice.
_QUERY = re.compile(
    r"(?:find|check|compare|review|reconcile|look up) (?:the )?(?:my )?"
    r"(?:(imap|workspace) )?yesterday(?:'s|’s|s)? (?:supplier )?"
    r"(?:invoice from (.{1,80}?)|(.{1,80}?) invoice)"
    r"(?:,? (?:and )?(?:compare|check|reconcile|match) (?:it|that))?"
    r" (?:with|against|to) (?:the |its |my )?(?:purchase orders?|pos?)"
    r"(?:,? (?:and )?(?:prepare|give me|show|make|write|create) (?:a |the )?(?:discrepancy )?report)?",
    re.I,
)
_CHOICE = re.compile(
    r"(?:(?:use|choose|select|compare|check|show) )?(?:the )?(?:invoice |number )?"
    r"(first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|[1-9]|10)"
    r"(?: one| invoice)?", re.I)
_SUBJECT = re.compile(r"invoice(?: ref(?:erence)?| no\.?)?[\s:#]+([a-z0-9][a-z0-9./_-]{0,63})",re.I)
_FIELDS = {"supplier","po","sku","quantity","unit price","total"}
_FORMAT = ("I need a single plain-text invoice. Use subject “Invoice INV-17” and one line each for "
           "Supplier, PO, SKU, Quantity, Unit price and Total. Include currency on both amounts.")


class Ambiguous(MailError):
    """The user needs to select a source before private data can be read."""


@dataclass(frozen=True)
class Candidates:
    source: str
    identity: object
    day: date
    supplier: str
    matches: tuple


def query(line):
    from .app_conversation import normalize
    return _QUERY.fullmatch(normalize(line))


def choice(line):
    from .app_conversation import normalize
    return _CHOICE.fullmatch(normalize(line))


def _match_header(who, subject, sent, supplier, day):
    name, address = parseaddr(who or "")
    if not address or name.casefold() != supplier.casefold():
        return None
    try:
        when = parsedate_to_datetime(sent or "")
        if when.tzinfo is None:
            raise ValueError
        local = when.astimezone().date()
    except (ValueError, OverflowError, TypeError, OSError):
        raise MailError("An invoice date could not be verified. Check the original message in Gmail.") from None
    if local != day:
        return None
    ref = _SUBJECT.fullmatch(subject or "")
    if not ref or mask_secrets(ref[1]) != ref[1]:
        raise MailError("An invoice subject is unclear. " + _FORMAT)
    return ref[1]


def find(match, day, *, voice_memory=None):
    source, after, before = match.groups()
    return find_supplier(after or before, day, source, voice_memory=voice_memory)


def find_supplier(name, day, source=None, *, voice_memory=None):
    if voice_memory is not None:
        # Whisper sometimes splits a single word. Only use spellings present
        # on local orders, then require exact matches in the email and PO.
        with voice_memory._lock:
            known = voice_memory.conn.execute(
                "SELECT DISTINCT supplier COLLATE NOCASE FROM supplier_orders "
                "WHERE replace(supplier,' ','') = ? COLLATE NOCASE LIMIT 2",
                (name.replace(" ",""),)
            ).fetchall()
        if len(known)>1:
            raise Ambiguous("More than one supplier sounds like that. Type the exact supplier name in chat.")
        if known:
            name = known[0][0]
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 .'-]{0,79}",name) or mask_secrets(name) != name:
        raise MailError("Use the exact supplier name, without credentials or extra instructions.")
    enabled = [key for key,settings in (("imap",gmail.gmail_status()),("workspace",google_workspace.status()))
               if settings.get("configured")]
    if not source and len(enabled)>1:
        raise Ambiguous("Choose a mailbox. Start with “Find IMAP yesterday’s…” or “Find Workspace yesterday’s…”.")
    source = source.lower() if source else next(iter(enabled),None)
    if source not in enabled:
        raise MailError("Connect the selected mailbox in Apps and test its read permissions.")
    checkpoint()
    identity, rows, more = mail_reader.read(source,sender=name,invoice_day=day)
    if more:
        raise MailError("More than ten invoice candidates. Review the inbox before comparing. I cannot verify a unique match.")
    matches = []
    for uid,who,subject,sent in rows:
        ref = _match_header(who,subject,sent,name,day)
        if ref:
            matches.append((uid,ref))
    if not matches:
        raise MailError("No invoice matched yesterday’s local message date and exact supplier display name "
                        "in the checked inbox headers. Check the sender and subject in Gmail.")
    if len({ref.casefold() for _,ref in matches}) != len(matches):
        raise Ambiguous("Several messages use the same invoice reference. Check the originals in Gmail first.")
    return Candidates(source,identity,day,name,tuple(matches))


def _parse(message):
    if (message.is_multipart() or message.get_content_type() != "text/plain"
            or message.is_attachment() or message.get_filename()):
        raise MailError(_FORMAT)
    fields = {}
    for line in message.get_content().splitlines():
        if not line.strip():
            continue
        label,sep,value = line.partition(":")
        key = label.strip().casefold()
        if not sep or key not in _FIELDS or key in fields or not value.strip():
            raise MailError("Missing, duplicate or unsupported invoice fields. " + _FORMAT)
        fields[key] = value.strip()
    if fields.keys()!=_FIELDS:
        raise MailError(_FORMAT)
    return fields


def _amount(value):
    pair = re.fullmatch(r"([A-Z]{3})\s+(\d+(?:\.\d{1,2})?)",value.upper())
    if not pair:
        raise MailError(_FORMAT)
    return pair[1],suppliers._positive(pair[2])


@dataclass(frozen=True)
class Evidence:
    ref: str
    po: str
    sku: str
    currency: str
    billed: Decimal
    price: Decimal
    total: Decimal
    ordered: Decimal
    order_price: Decimal
    expected: Decimal
    order_snapshot: tuple


def _selected_message(selection, index):
    uid, ref = selection.matches[index]
    checkpoint()
    msg = mail_reader.read(selection.source,selection=(selection.identity,uid),invoice_day=selection.day)
    checkpoint()
    if _match_header(str(msg["From"]),str(msg["Subject"]),str(msg["Date"]),
                     selection.supplier,selection.day) != ref:
        raise MailError("The selected invoice changed. Run a fresh comparison.")
    return ref, msg


def verified(memory, selection, index):
    # Spreadsheet writes still require a single verified row.
    return _single(memory, selection, *_selected_message(selection, index))


def _single(memory, selection, ref, msg):
    fields = _parse(msg)
    po = fields["po"].upper()
    if not re.fullmatch(r"PO-[A-Z0-9_-]{1,64}",po):
        raise MailError("I need an exact PO code on the invoice.")
    with memory._lock:
        order = memory.conn.execute("SELECT * FROM supplier_orders WHERE code=?", (po,)).fetchone()
    if order is None:
        raise MailError("The referenced purchase order is missing. Check Show purchase orders.")
    if not (fields["supplier"].casefold()==selection.supplier.casefold()==order["supplier"].casefold()):
        raise MailError("The supplier names differ. Check the sender, invoice and PO.")
    sku = fields["sku"]
    if sku != order["sku"] or not re.fullmatch(r"[A-Za-z0-9._/-]{1,120}",sku):
        raise MailError("The invoice SKU could not be matched to the PO. Check the item code.")
    currency, price = _amount(fields["unit price"])
    unit,total = _amount(fields["total"])
    if currency != unit or unit != order["currency"]:
        raise MailError("The invoice and order currencies must match. I made no conversion.")
    billed = suppliers._positive(fields["quantity"])
    ordered = suppliers._positive(order["qty"])
    order_price = suppliers._positive(order["unit_cost"])
    if suppliers._cost(billed,price) != total:
        raise MailError("The invoice arithmetic is inconsistent. Check taxes, discounts and line items.")
    expected = suppliers._cost(ordered,order_price)
    return Evidence(ref,po,sku,unit,billed,price,total,ordered,order_price,expected,tuple(order))


def compare(memory, selection, index):
    ref, msg = _selected_message(selection, index)
    if (not msg.is_multipart() and msg.get_content_type() == "text/plain"
            and not msg.is_attachment() and not msg.get_filename()):
        text = msg.get_content()
        if isinstance(text, str) and re.search(r"(?im)^\s*item\s*:", text):
            from .invoice_multiline import InvoiceError, compare_with_orders, parse_invoice_text
            try:
                invoice = parse_invoice_text(text)
            except InvoiceError as exc:
                raise MailError("Check the structured invoice fields and line items in the original message.") from exc
            if (invoice["invoice"] != ref or invoice["supplier"].casefold() != selection.supplier.casefold()
                    or not invoice["po_codes"]
                    or not all(re.fullmatch(r"PO-[A-Z0-9_-]{1,64}", code) for code in invoice["po_codes"])):
                raise MailError("Check the message reference, supplier and exact PO codes before comparing.")
            report = compare_with_orders(memory, invoice)
            summary = ("The invoice line items match." if report["status"] == "matched"
                       else "I found issues in the invoice comparison.")
            return ("\n".join([report["summary"], *report["issues"],
                              "I haven't verified sender identity, delivery or payment."]),
                    summary + " The private report is on screen.")
    proof = _single(memory, selection, ref, msg)
    ref, po, sku, unit = proof.ref, proof.po, proof.sku, proof.currency
    billed, price, total = proof.billed, proof.price, proof.total
    ordered, order_price, expected = proof.ordered, proof.order_price, proof.expected
    delta, difference = billed-ordered, total-expected
    quantity = f"{abs(delta):f} {'extra' if delta>0 else 'fewer'} units" if delta else "Quantity matches"
    amount = f"{unit} {abs(difference):,.2f} {'above' if difference>0 else 'below'} PO" if difference else "Total matches"
    changed = bool(delta or difference or price!=order_price)
    summary = "I found a discrepancy." if changed else "The compared invoice fields match."
    return ("\n".join([
        f"{ref} vs {po} · {sku} · {selection.day.isoformat()} · {selection.source.upper()}",
        f"Invoice · {billed:f} × {unit} {price:,.2f} = {unit} {total:,.2f}",
        f"Local PO · {ordered:f} × {unit} {order_price:,.2f} = {unit} {expected:,.2f}",
        f"{quantity} · {amount}" + (" · unit price differs" if price!=order_price else ""),
        "I compared the email with the local order. I haven't verified the sender, delivery or payment.",
    ]), summary+" The private report is on screen.")
