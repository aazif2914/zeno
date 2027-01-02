"""Mailbox intent, temporary result references and private presentation."""

from __future__ import annotations

import hashlib
import re
import threading
import time
from dataclasses import dataclass, replace
from datetime import date, timedelta
from collections import OrderedDict

from . import dialogue, gmail, google_workspace, mail_reader, mail_watch
from .actions import ActionResult

_MAIL = re.compile(
    r"(?:(?:check|show|list|read|open|fetch|get|look (?:at|through)|search|find|refresh|what(?:'s| is) in|"
    r"do i have|have i got|are there|is there|have i received|any|tell me about|how many)(?: me)? )?"
    r"(?:(?:my|the|any|all|new|latest|recent|unread|last|google|workspace|gmail|imap) )*"
    r"(?:inbox|e-?mails?|gmail|mail|gmail messages|unread messages|messages in my inbox)"
    r"(?: (?:in (?:my )?(?:inbox|gmail)|for (?:new|unread) (?:messages|emails|mail)|do i have|are there|again|now|please))?"
    r"(?: from (.+))?",
    re.I,
)
_SELECT = re.compile(
    r"(?:please )?(?:read|open|show|preview)(?: me)? (?:the )?(?:email |message |number )?"
    r"(first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|[0-9]{1,2})"
    r"(?: (?:one|email|message))?",
    re.I,
)
_ORDER = "first second third fourth fifth sixth seventh eighth ninth tenth".split()
_CUSTOMER = re.compile(
    r"(?:find|show|check|list)(?: me)? (?:my )?(?:(?:imap|workspace) )?(?:emails?|mail|messages) "
    r"(?:from (?:the )?customer (?:for|on)|for) (?:woocommerce )?order(?: number)? #?([1-9]\d{0,17})",
    re.I,
)


def private_mail_request(line: str) -> bool:
    """Recognize private queries without fetching mail or establishing a selection."""
    from .invoice_compare import query
    return bool(query(line) or _PRIORITY.fullmatch(line) or _MAIL.fullmatch(line) or _CUSTOMER.fullmatch(line) or _SELECT.fullmatch(line))


_PRIORITY = re.compile(r"(?:check|show|list|read)(?: my)? (?:(?:imap|workspace) )?"
                       r"(?:urgent|important|priority) (?:mail|emails?|gmail)", re.I)
_SIGNAL = re.compile(
    r"\b(?:urgent|priority|important|asap|action (?:required|needed)|overdue|deadline|"
    r"due (?:today|tomorrow)|security alert|payment failed|time sensitive|respond by)\b", re.I
)


@dataclass(frozen=True)
class Selection:
    source: str
    identity: object
    ids: tuple
    unread: bool
    sender: str
    expires: float
    focused: bool = True
    order: str = ""
    priority: bool = False
    invoices: object = None


def result(message, status="done", *, spoken=None, operation="mail.list", count=0):
    answer = ActionResult(message, status)
    answer.private_result = True
    answer.spoken = spoken or message
    answer.trace = {"operation": operation, "status": status, "items": count}
    return answer


class MailConversation:
    """One cache per Brain. Store references only, never bodies or credentials."""

    def __init__(self):
        self._selections = OrderedDict()
        self._searches = {}
        self._cancelled_reads = OrderedDict()
        self._lock = threading.Lock()

    def clear(self, thread=None):
        with self._lock:
            if thread is None:
                self._selections.clear()
                self._searches.clear()
                self._cancelled_reads.clear()
            else:
                self._selections.pop(thread, None)
                self._searches.pop(thread, None)
                self._cancelled_reads.pop(thread, None)

    def interrupt(self, thread):
        with self._lock:
            self._searches.pop(thread, None)
            self._cancelled_reads.pop(thread, None)
            prior = self._selections.get(thread)
            if prior and prior.focused:
                self._selections[thread] = replace(prior, focused=False)

    def claim_invoice_retry(self, thread, request_id, text):
        """One short-lived retry of the same cancelled read, never a write or a numbered choice."""
        from .invoice_compare import query
        match = query(text)
        if not match:
            return False
        with self._lock:
            retry = self._cancelled_reads.get(thread)
            if (retry and retry[0] == request_id and retry[1] > time.monotonic()
                    and retry[2] == hashlib.sha256(match.string.encode()).digest()):
                del self._cancelled_reads[thread]
                return True
        return False

    def _compare_invoice(self, match, pick, prior, thread, memory, search, voice=False):
        from . import invoice_compare, suppliers
        from .turn_lifecycle import TurnCancelled, current_turn, model_wait

        def answer(message, status, **kwargs):
            return result(message, status, operation="supplier.compare", **kwargs)

        try:
            if match:
                with self._lock:
                    if self._searches.get(thread) is not search:
                        return answer("A newer request replaced this comparison.","clarify")
                    self._selections.pop(thread, None)
                # Use the same cancellable read window as model inference.
                with model_wait():
                    batch = invoice_compare.find(match, date.today()-timedelta(days=1),
                                                 voice_memory=memory if voice else None)
                with self._lock:
                    if self._searches.get(thread) is not search:
                        return answer("A newer request replaced this comparison.","clarify")
                    if len(batch.matches)>1:
                        self._selections[thread] = Selection(batch.source,batch.identity,(),False,"",
                                                            time.monotonic()+300,invoices=batch)
                        if len(self._selections)>32:
                            self._selections.popitem(last=False)
                if len(batch.matches)>1:
                    prompt = "Which invoice should I compare? Say “use the second one” or choose a number."
                    labels = [f"{i}. {ref}" for i,(_,ref) in enumerate(batch.matches,1)]
                    return answer("\n".join([prompt,*labels]),"clarify",spoken=prompt)
                index = 0
            else:
                batch = prior.invoices
                token = pick[1].lower()
                index = int(token)-1 if token.isdigit() else _ORDER.index(token)
                if not 0<=index<len(batch.matches):
                    return answer("Choose a number from the invoice list.","clarify")
                with self._lock:
                    if self._selections.get(thread) is not prior:
                        return answer("The selection changed. Run a fresh comparison.","clarify")
            with model_wait():
                report,spoken = invoice_compare.compare(memory,batch,index)
            # Keep the same numbered list through a timeout. Never consume
            # a new selection made while the previous read was in flight.
            with self._lock:
                if self._searches.get(thread) is not search:
                    return answer("A newer request replaced this comparison.","clarify")
                if prior is not None:
                    if self._selections.get(thread) is not prior or prior.expires <= time.monotonic():
                        return answer("The selection changed. Run a fresh comparison.","clarify")
                    del self._selections[thread]
            return answer(report,"done",spoken=spoken,count=1)
        except TurnCancelled:
            turn = current_turn.get()
            if match and turn and turn.channel == "text" and turn.request_id:
                with self._lock:
                    if self._searches.get(thread) is search:
                        self._cancelled_reads[thread] = (turn.request_id, time.monotonic()+300,
                                                         hashlib.sha256(match.string.encode()).digest())
                        if len(self._cancelled_reads)>32:
                            self._cancelled_reads.popitem(last=False)
            raise
        except invoice_compare.Ambiguous as error:
            return answer(str(error),"clarify")
        except mail_reader.MailError as error:
            return answer(str(error),"failed")
        except (suppliers.ReviewError,ValueError,ArithmeticError,LookupError):
            return answer("I couldn't verify the invoice values. Check the original message and PO.","failed")

    def handle(self, text, thread, memory=None, *, voice=False):
        # Inbox and invoice searches share numbered references. Whichever
        # started last owns this thread, regardless of network completion order.
        search = object()
        with self._lock:
            self._searches[thread] = search
            self._cancelled_reads.pop(thread, None)
        try:
            return self._handle(text, thread, memory, voice, search)
        finally:
            with self._lock:
                if self._searches.get(thread) is search:
                    del self._searches[thread]

    def _handle(self, text, thread, memory, voice, search):
        line = " ".join(text.split()).strip(" .!?")
        line = re.sub(r"^(?:(?:can|could|would|will) you |please |zeno[, ]+)+", "", line, flags=re.I)
        low = line.casefold()
        if low in ("open gmail", "open mail"):
            self.interrupt(thread)
            return None  # Preserve the existing desktop launch commands.
        if memory is not None:
            if low in (
                "gmail digest",
                "mail digest",
                "show my gmail alerts",
                "quiet gmail alerts at night",
                "allow gmail alerts at night",
            ):
                state = mail_watch.status(memory)
                if not state["enabled"]:
                    return result(
                        "Gmail alerts are off. Say 'enable Gmail alerts' to start.",
                        "clarify",
                        operation="mail.alerts",
                    )
                if low.endswith("at night"):
                    try:
                        state = mail_watch.update(
                            memory, "nights" if low.startswith("quiet") else "anytime", state["revision"]
                        )
                    except mail_reader.MailError as error:
                        return result(str(error), "failed", operation="mail.alerts")
                count = state["pending"]
                quiet = (
                    "Popups are muted from 10 PM to 8 AM."
                    if state["nights"]
                    else "Popups are allowed at night."
                )
                text = f"{count} new messages since the last cleared alert. {quiet}"
                if state["issue"]:
                    text += " " + state["issue"]
                return result(
                    text, "partial" if state["issue"] else "done", operation="mail.alerts", count=count
                )
            if low in (
                "gmail status",
                "what can you do with gmail",
                "gmail alert status",
                "mail alert status",
            ):
                configured = (
                    gmail.gmail_status()["configured"] or google_workspace.status()["configured"]
                )
                state = mail_watch.status(memory)
                if not configured:
                    return result(
                        "Open Apps and connect Gmail first.", "clarify", operation="mail.status"
                    )
                alerts = state["issue"] or (
                    "IMAP alerts are enabled." if state["enabled"] else "IMAP alerts are off."
                )
                return result(
                    "Mail is configured. Ask me to check your inbox, list unread mail or preview a numbered message. "
                    + alerts,
                    operation="mail.status",
                )
            if low in (
                "enable gmail alerts",
                "turn on gmail alerts",
                "pause gmail alerts",
                "turn off gmail alerts",
                "disable gmail alerts",
                "stop gmail alerts",
            ):
                enable = low.startswith(("enable", "turn on"))
                try:
                    state = mail_watch.update(memory, "enable" if enable else "pause")
                except mail_reader.MailError as error:
                    return result(str(error), "failed", operation="mail.alerts")
                if state["issue"]:
                    return result(state["issue"], "partial", operation="mail.alerts")
                return result(
                    (
                        "Gmail alerts are enabled. The desktop scheduler checks every five minutes while running."
                        if enable
                        else "Gmail alerts are paused."
                    ),
                    operation="mail.alerts",
                )

        with self._lock:
            if self._searches.get(thread) is not search:
                return result("A newer request replaced this search.", "clarify")
            for key in [k for k, v in self._selections.items() if v.expires <= time.monotonic()]:
                del self._selections[key]
            prior = self._selections.get(thread)
        from . import invoice_compare
        invoice = invoice_compare.query(line)
        if invoice and memory is not None:
            return self._compare_invoice(invoice,None,None,thread,memory,search,voice)
        if prior and prior.invoices:
            pick = invoice_compare.choice(line)
            if pick and prior.focused and memory is not None:
                return self._compare_invoice(None,pick,prior,thread,memory,search)
            with self._lock:
                if self._selections.get(thread) is prior and self._searches.get(thread) is search:
                    self._selections.pop(thread, None)
            prior = None
        if prior and prior.focused and dialogue.is_replay(line):
            return result(
                "The last result was private. I can check your inbox again or preview a numbered message.",
                "clarify",
                operation="mail.status",
            )
        selection = _SELECT.fullmatch(low)
        if prior and not prior.focused and not (selection and re.search(r"\bemail\b", low)):
            # Only explicit email references survive an intervening topic.
            prior = None
        follow = low in (
            "only unread",
            "just unread",
            "only the unread ones",
            "anything new",
            "check again",
            "show all",
            "what changed",
            "any new ones",
            "what's new",
        )
        customer = _CUSTOMER.fullmatch(line)
        priority = bool(_PRIORITY.fullmatch(line)) or bool(follow and prior and prior.priority and low != "show all")
        match = customer or _MAIL.fullmatch("imap inbox" if low == "mail inbox" else "inbox" if priority else line)
        order = customer[1] if customer else (prior.order if follow and prior else "")
        if not match and not prior:
            if selection and re.search(r"\b(?:email|message)\b", low):
                return result("Check your inbox first so I can identify the right message.", "clarify")
            return None
        if not match and not selection and not follow:
            # Another topic must not silently bind a later generic ordinal to mail.
            self.interrupt(thread)
            return None
        try:
            if selection:
                word = selection[1]
                index = int(word) - 1 if word.isdigit() else _ORDER.index(word)
                if index < 0 or index >= len(prior.ids):
                    return result(
                        "That number isn't in the last inbox list. Which listed message?", "clarify"
                    )
                body = mail_reader.read(prior.source, selection=(prior.identity, prior.ids[index]))
                with self._lock:
                    if self._searches.get(thread) is not search or self._selections.get(thread) is not prior:
                        return result("A newer request replaced this preview.", "clarify")
                    self._selections[thread] = replace(prior, focused=True)
                return result(
                    f"Message {index + 1} · private preview\n{body}",
                    operation="mail.preview",
                    count=1,
                    spoken=f"I found message {index + 1}. I'll keep it private. Use dashboard chat for a preview.",
                )
            if follow:
                source, sender, unread = prior.source, prior.sender, prior.unread
                if "unread" in low:
                    unread = True
                if low == "show all":
                    unread = False
            else:
                sender = match[1] or ""
                request = low.split(" from ", 1)[0]
                unread = bool(re.search(r"\b(?:unread|new)\b", request))
                imap = gmail.gmail_status()["configured"]
                workspace = google_workspace.status()["configured"]
                if "workspace" in request:
                    source = "workspace"
                elif "imap" in request or low == "mail inbox":
                    source = "imap"
                elif imap and workspace:
                    with self._lock:
                        if self._searches.get(thread) is search:
                            self._selections.pop(thread, None)
                    if priority:
                        return result("Which mailbox? Say 'check IMAP priority mail' or 'check Workspace priority mail'.",
                                      "clarify", operation="mail.priority")
                    if order:
                        return result(
                            f"Choose a mailbox. Say 'find IMAP emails for order {order}' or "
                            f"'find Workspace emails for order {order}'.",
                            "clarify",
                            operation="mail.customer",
                        )
                    return result(
                        "Two mail connections are configured. Say 'check IMAP inbox' or 'check Workspace inbox'.",
                        "clarify",
                    )
                else:
                    source = "workspace" if workspace else "imap"
            if order:
                if not (
                    gmail.gmail_status()["configured"]
                    if source == "imap"
                    else google_workspace.status()["configured"]
                ):
                    raise mail_reader.MailError(
                        "Connect the selected mailbox in Apps before looking up a customer."
                    )
                address = mail_reader.order_address(order)
                if follow and sender.casefold() != address.casefold():
                    raise mail_reader.MailError(
                        "The order's billing address changed. Request a fresh lookup."
                    )
                sender = address
            identity, rows, more = mail_reader.read(source, unread, sender)
            if order:
                rows = mail_reader.exact_sender(rows, sender)
            checked = len(rows)
            if priority:
                rows = [row for row in rows if _SIGNAL.search(row[2] or "")]
            ids = tuple(row[0] for row in rows)
            current = Selection(
                source, identity, ids, unread, sender, time.monotonic() + 600, order=order, priority=priority
            )
            with self._lock:
                if self._searches.get(thread) is not search:
                    return result("A newer request replaced this search.", "clarify")
                self._selections[thread] = current
                self._selections.move_to_end(thread)
                if len(self._selections) > 32:
                    self._selections.popitem(last=False)
            label = "unread " if unread else ""
            if order:
                summary = f"{len(rows)} exact {label}sender matches in the checked inbox results."
                if more:
                    summary += " Only the ten latest candidates were checked."
                lines = [
                    f"{n}. {subject or 'No subject'} · {date or 'Date unknown'}"
                    for n, (_, _, subject, date) in enumerate(rows, 1)
                ]
                return result(
                    "\n".join(
                        [
                            f"Order #{order} · {summary}",
                            "A matching From address doesn't verify identity or the order discussed.",
                            *lines,
                        ]
                    ),
                    spoken=summary,
                    operation="mail.customer",
                    count=len(rows),
                )
            if priority:
                summary = (f"I found {len(rows)} possible priorities in {checked} recent subject lines. "
                           "I haven't checked the message bodies.")
                if more:
                    summary += " Older messages are outside this view."
                lines = [f"{n}. {who} — {subject}" for n, (_, who, subject, _) in enumerate(rows, 1)]
                return result("\n".join([summary, *lines]), spoken=summary,
                              operation="mail.priority", count=len(rows))
            if not rows:
                return result(
                    f"No {label}messages matched in your inbox."
                    if sender or unread
                    else "Your inbox is empty."
                )
            summary = f"I found {len(rows)} {label}message{'s' if len(rows) != 1 else ''}."
            if more:
                summary = f"Showing the ten latest {label}messages. There are more."
            if prior and (prior.source, prior.identity, prior.unread, prior.sender) == (
                source,
                identity,
                unread,
                sender,
            ):
                added = len(set(ids) - set(prior.ids))
                if prior.ids == ids:
                    summary = "I checked again. The same messages are in this view."
                elif added:
                    summary = f"{added} new in this view since I last checked."
                else:
                    summary = "The inbox list changed. No additional messages in this view."
            if more and "ten latest" not in summary:
                summary += " Showing the latest ten only."
            lines = [
                f"{n}. {who or 'Unknown sender'} — {subject or 'No subject'} · {date or 'Date unknown'}"
                for n, (_, who, subject, date) in enumerate(rows, 1)
            ]
            return result("\n".join([summary, *lines]), count=len(rows), spoken=summary)
        except mail_reader.MailError as exc:
            with self._lock:
                if self._searches.get(thread) is search:
                    self._selections.pop(thread, None)
            return result(
                str(exc),
                "failed",
                operation="mail.preview" if selection else "mail.customer" if order else "mail.list",
            )
