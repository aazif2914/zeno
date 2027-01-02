"""Local app capabilities shared by dashboard examples, chat and voice.

A registered read has an exact intent, bounded argument, scope and implementation.
No app output becomes a prompt or a command. Keep writes out of this table.
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
import hashlib
import logging
import re
import threading
import time
from typing import Callable

from . import app_reads as read, dialogue
from . import app_briefing
from .mail_conversation import result

NAMES = {
    "gmail": "Gmail",
    "workspace": "Google Workspace",
    "discord": "Discord",
    "instagram": "Instagram",
    "woocommerce": "WooCommerce",
    "spotify": "Spotify",
    "smart_home": "Home Assistant",
    "broker": "Alpaca",
    "android": "Android USB",
    "tuya": "Tuya LAN",
}


@dataclass(frozen=True)
class Read:
    app: str
    op: str
    example: str
    handler: Callable
    intent: str

    @property
    def key(self):
        return self.app + "." + self.op


READS = (
    Read(
        "woocommerce",
        "customers",
        "Check customer emails",
        read.store,
        r"(?:unread )?customer (?:emails?|e-mails?|mail|messages)",
    ),
    Read(
        "woocommerce",
        "fulfillment",
        "Check fulfillment risks",
        read.store,
        r"(?:woocommerce )?(?:fulfil{1,2}ment risks?|orders at risk|shipping risks?)",
    ),
    Read(
        "instagram",
        "profile",
        "Check my Instagram profile",
        read.instagram,
        r"(?:instagram|ig|insta)(?: profile| stats| followers| account)?|how many (?:instagram |insta )?followers (?:do i have|have i got) on (?:instagram|insta)|how many instagram followers do i have",
    ),
    Read(
        "instagram",
        "media",
        "Show my latest Instagram posts",
        read.instagram,
        r"(?:instagram|insta|ig) (?:media|posts|recent posts|latest posts)|posts on (?:my )?(?:instagram|insta)",
    ),
    Read(
        "instagram",
        "engagement",
        "Check Instagram engagement",
        read.instagram,
        r"(?:instagram|insta|ig) (?:engagement|likes and comments|post performance)|how are my instagram posts doing",
    ),
    Read("instagram", "threads", "Show Instagram conversations", read.instagram,
         r"(?:instagram|insta|ig) (?:dm threads|direct messages|inbox|messages|conversations|dms?)|dm list"),
    Read("instagram", "comments", "Show Instagram comments", read.instagram,
         r"(?:instagram|ig|insta) comments(?: on (?:the )?latest post)?"),
    Read("workspace", "meeting", "Prepare my next meeting", read.workspace,
         r"(?:prepare(?: for)? (?:my |the )?next meeting|(?:next )?meeting (?:prep|brief|briefing))"),
    Read(
        "discord",
        "bot",
        "Check my Discord bot",
        read.discord,
        r"discord(?: bot)?(?: status)?|is (?:my )?discord bot (?:online|running)",
    ),
    Read(
        "discord",
        "servers",
        "List my Discord servers",
        read.discord,
        r"discord (?:servers|guilds)|servers on discord",
    ),
    Read(
        "spotify",
        "devices",
        "Show Spotify devices",
        read.music,
        r"spotify (?:devices|players)|devices on spotify",
    ),
    Read(
        "spotify",
        "search",
        "Search Spotify for jazz",
        read.music,
        r"(?:search spotify for |spotify search |find on spotify )(.{1,140})|(?:find|search for|look up) (.{1,140}) on spotify",
    ),
    Read(
        "woocommerce",
        "overview",
        "Check my store",
        read.store,
        r"(?:woocommerce(?: store)?|store|shop)(?: status| summary| overview)?|how(?:'s| is) my store(?: doing)?",
    ),
    Read(
        "woocommerce",
        "orders",
        "Show recent store orders",
        read.store,
        r"(?:(?:woocommerce|shop|store) )?orders(?: on woocommerce)?|(?:woocommerce |store )?order(?: number| id)? #?(?P<id>[1-9]\d{0,17})",
    ),
    Read(
        "woocommerce",
        "stock",
        "Show out of stock products",
        read.store,
        r"(?:woocommerce )?out[- ]of[- ]stock(?: products| items)?|what(?:'s| is) out of stock(?: in my store)?",
    ),
    Read(
        "woocommerce",
        "processing",
        "Check processing orders",
        read.store,
        r"(?:(?:woocommerce|store) )?(?:processing orders|orders to ship|orders awaiting fulfillment)|which orders need shipping",
    ),
    Read(
        "broker",
        "account",
        "Check my Alpaca paper account",
        read.paper,
        r"(?:alpaca(?: paper)?|paper trading) (?:account|balance|equity|cash)(?: balance)?",
    ),
    Read(
        "broker",
        "positions",
        "List my Alpaca positions",
        read.paper,
        r"(?:alpaca(?: paper)?|paper trading) (?:positions|holdings|portfolio)",
    ),
    Read(
        "smart_home",
        "entities",
        "List Home Assistant devices",
        read.home,
        r"(?:home assistant|smart home)(?: devices| entities| states)?|home list",
    ),
    Read(
        "smart_home",
        "lights",
        "Check my lights",
        read.home,
        r"(?:home assistant |smart home )?lights(?: status)?|which lights are on",
    ),
    Read(
        "tuya",
        "states",
        "Check Tuya devices",
        read.tuya,
        r"tuya(?: lan)?(?: devices| status| switches)?",
    ),
    Read(
        "android",
        "info",
        "Check my Android phone",
        read.android,
        r"android(?: usb)?(?: phone| device)?(?: info| status| version)?|usb phone|is my android phone connected",
    ),
    Read(
        "workspace",
        "calendar",
        "Check my Google Calendar",
        read.workspace,
        r"(?:google )?calendar(?: events)?|(?:upcoming |next )?(?:meetings|events)|what(?:'s| is) on my (?:google )?calendar",
    ),
    Read(
        "workspace",
        "tasks",
        "Show my Google Tasks",
        read.workspace,
        r"(?:open )?google tasks|tasks on google",
    ),
    Read(
        "workspace",
        "drive",
        "List my Google Drive files",
        read.workspace,
        r"(?:google )?drive files|google drive|files (?:in|on) (?:my )?(?:google )?drive",
    ),
)

MAIL = ("Check my inbox", "Show unread mail", "Gmail status")
FOLLOW = {"check again", "refresh that", "what changed", "any changes", "refresh it"}


def examples(app):
    if app == "gmail":
        return list(MAIL)
    return [r.example for r in READS if r.app == app]


def normalize(text):
    line = " ".join(text.split()).strip(" .!?")
    line = re.sub(r"^(?:(?:can|could|would|will) you |please |zeno[, ]+)+", "", line, flags=re.I)
    return re.sub(r"[, ]+please$", "", line, flags=re.I)


def spoken_read(text):
    """Resolve observed ASR homophones only for complete local read commands.

    Never rewrite ordinary dictation, typed names, senders, device targets or writes.
    """
    line = normalize(text)
    if re.fullmatch(r"(?:check|list|show)(?: my)? (?:to your|to ya|two ya) devices", line, re.I):
        return "check Tuya devices"
    if re.fullmatch(
        r"(?:show|check|list|read)(?: me)?(?: my)? (?:on red|un red|unread) (?:mail|male)", line, re.I
    ):
        return "show unread mail"
    # Restrict the genre correction to a standalone spoken catalog query.
    if re.fullmatch(r"(?:search spotify for|spotify search) jaz", line, re.I):
        return "search Spotify for jazz"
    return text


def match_read(line):
    if line.casefold() in ("calendar", "orders", "home tuya list"):
        return None  # Preserve local calendar, order tracker and setup commands.
    # Only searches may have a free-text argument. Never reinterpret a write as a read.
    search = next(r for r in READS if r.op == "search")
    query = re.fullmatch(search.intent, line, re.I)
    if query:
        return search, query[1] or query[2]
    line = re.sub(
        r"^(?:check|show|read|list|fetch|get|look at|tell me about)(?: me)? ", "", line, flags=re.I
    )
    line = re.sub(r"^(?:my |the )?(?:latest |recent )?", "", line, flags=re.I)
    for entry in READS:
        if entry.op == "search":
            continue
        match = re.fullmatch(entry.intent, line, re.I)
        if match:
            return entry, match.groupdict().get("id") or ""
    return None


def help_for(line):
    if re.fullmatch(
        r"(?:read|check|show|open|list)(?: me)? (?:my )?(?:instagram|insta|ig) (?:dms|messages|inbox)",
        line,
        re.I,
    ):
        return result(
            "Say Show Instagram conversations, then Read Instagram conversation 1.",
            "clarify",
            operation="apps.help",
        )
    probe = re.fullmatch(
        r"(?:test|verify|check) (?:my )?(.+?) (?:connection|access)|"
        r"is (?:my )?(.+?) (?:connected|working)",
        line,
        re.I,
    )
    if probe:
        name = (probe[1] or probe[2]).casefold()
        for key, label in NAMES.items():
            if name not in (key.replace("_", " "), label.lower()):
                continue
            from .service_setup import probe as test_connection

            try:
                state = test_connection(key)
                ok = state["state"] == "Connected"
                note = state["detail"] or ("Access verified." if ok else "Open Apps to check settings.")
                return result(
                    f"{label} · {state['state']}. {note}",
                    "done" if ok else "failed",
                    operation=key + ".check",
                    count=int(ok),
                )
            except Exception:
                return result(
                    f"I couldn't check {label}. Test it in Apps.", "failed", operation=key + ".check"
                )
    if line.casefold() in (
        "connected apps",
        "list my connected apps",
        "what apps are connected",
        "show my connected apps",
        "what can you do with my apps",
    ):
        from .service_setup import statuses

        data = statuses()
        rows = [f"{name} · {data[key]['state']} · {examples(key)[0]}" for key, name in NAMES.items()]
        n = sum(item["state"] == "Connected" for item in data.values())
        summary = f"{n} recently verified. Open Apps to test access or see examples."
        return result(
            "\n".join([summary, *rows]), spoken=summary, operation="apps.list", count=len(rows)
        )
    match = re.fullmatch(
        r"(?:what can you do (?:with|on)|how (?:can|do) i use|help with) (?:my )?(.+)", line, re.I
    )
    if match:
        for key, name in NAMES.items():
            if match[1].casefold() in (name.lower(), key.replace("_", " ")):
                samples = examples(key)
                return result(
                    "Try “" + "”, “".join(samples) + "”. Test access in Apps.",
                    operation="apps.help",
                    count=len(samples),
                )


@dataclass(frozen=True)
class LastRead:
    entry: Read | None
    arg: str
    expires: float
    spoken: str
    snapshot: bytes
    briefing: app_briefing.Snapshot | None = None
    references: tuple = ()


class AppConversation:
    """One private read per thread for ten minutes. Retain no raw provider payloads."""

    def __init__(self):
        self._lock = threading.Lock()
        self._recent = OrderedDict()

    def clear(self, thread=None):
        with self._lock:
            if thread is None:
                self._recent.clear()
            else:
                self._recent.pop(thread, None)

    def handle(self, text, thread, *, brain=None):
        line = normalize(text)
        now = time.monotonic()
        with self._lock:
            for key in [k for k, item in self._recent.items() if item.expires <= now]:
                del self._recent[key]
            prior = self._recent.get(thread)
        from . import meta_dm
        if prior and prior.entry:
            key = prior.entry.key
            low = line.casefold()
            if key == "instagram.threads":
                pick = re.fullmatch(r"(?:read|open|show)(?: me)? (?:the )?(first|second|third|[1-9]\d?)"
                                    r"(?: one| conversation| thread| message)?", low)
                if pick:
                    number = {"first": "1", "second": "2", "third": "3"}.get(pick[1], pick[1])
                    return meta_dm.handle(brain, f"Read Instagram conversation {number}", prior.references)
            if key in {"woocommerce.orders", "woocommerce.overview", "woocommerce.processing"}:
                if low in {"which ones need shipping", "just processing", "what still needs shipping",
                           "which ones do i need to ship"}:
                    line = "Check processing orders"
            if key in {"instagram.media", "instagram.profile", "instagram.engagement"}:
                if low in {"what about the comments", "show the comments", "any comments", "who commented"}:
                    line = "Show Instagram comments"
                elif low in {"what about messages", "what about my dms", "who messaged me", "any messages"}:
                    line = "Show Instagram conversations"
            if key in {"workspace.calendar", "workspace.tasks"} and low in {
                "what about my next meeting", "when is my next meeting"
            }:
                line = "Prepare my next meeting"
        if meta_dm.is_private_command(line) and not match_read(line):
            refs = prior.references if prior and prior.entry and prior.entry.key=="instagram.threads" else ()
            return meta_dm.handle(brain,text,refs)
        if prior and dialogue.is_replay(line):
            return result(
                prior.spoken,
                prior.briefing.status if prior.briefing else "done",
                operation="apps.replay",
            )
        if line.casefold() in app_briefing.PHRASES or (
            prior and prior.briefing and line.casefold() in FOLLOW
        ):
            previous = prior.briefing if prior and line.casefold() in FOLLOW else None
            answer, snapshot = app_briefing.run(previous)
            if snapshot is None:
                self.clear(thread)
            else:
                with self._lock:
                    self._recent[thread] = LastRead(None, "", now + 600, snapshot.spoken, b"", snapshot)
                    self._recent.move_to_end(thread)
                    if len(self._recent) > 32:
                        self._recent.popitem(last=False)
            return answer
        if prior and line.casefold() in FOLLOW:
            entry, arg = prior.entry, prior.arg
        else:
            hit = match_read(line)
            if not hit:
                self.clear(thread)
                return help_for(line)
            entry, arg = hit
        try:
            view = entry.handler(entry.op, arg)
        except read.Unavailable as error:
            self.clear(thread)
            return result(str(error), "failed", operation=entry.key)
        except Exception as error:
            self.clear(thread)
            logging.getLogger(__name__).warning(
                "App read failed %s (%s)", entry.key, type(error).__name__
            )
            return result(
                f"I couldn't verify that result from {NAMES[entry.app]}. Test access in Apps.",
                "failed",
                operation=entry.key,
            )
        summary = view.summary
        snapshot = hashlib.sha256("\0".join((summary, *view.rows)).encode()).digest()
        if prior and prior.entry == entry and prior.arg == arg and line.casefold() in FOLLOW:
            if snapshot == prior.snapshot:
                summary = "No change in this view. " + summary
            else:
                summary = "This view changed. " + summary
        with self._lock:
            self._recent[thread] = LastRead(entry, arg, now + 600, view.summary, snapshot, references=view.references)
            self._recent.move_to_end(thread)
            if len(self._recent) > 32:
                self._recent.popitem(last=False)
        lines = [f"{i}. {row}" for i, row in enumerate(view.rows, 1)]
        if entry.key=="instagram.threads" and lines:
            lines.append("Read Instagram conversation 1 · Reply to Instagram 1 saying Thanks for asking")
        if entry.key == "spotify.search":
            lines.insert(0, f"Search for {read.clean(arg)}")
        return result(
            "\n".join([summary, *lines]), spoken=summary, operation=entry.key, count=view.count
        )
