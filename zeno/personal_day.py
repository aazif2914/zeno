"""Personal briefings and phrase-triggered local routines. No command execution."""
from __future__ import annotations

from datetime import datetime
import json
import re

from . import app_briefing, app_reads, google_workspace, workstation
from .app_conversation import READS, match_read, normalize
from .assistant_router import canonical
from .mail_conversation import result

_KIND = "personal_routine"
_DAY = {"what's on my plate today", "what's my day looking like", "how does my day look",
        "what do i have today", "what's on my schedule today", "what's on my calendar today",
        "what do i have planned today", "plan my day", "what's my day like", "what's next today",
        "what is on my calendar today", "what does my day look like", "walk me through my day"}
_REMIND = {"what are my reminders", "what reminders do i have", "show my reminders",
           "what's due today", "what do i need to remember", "read my reminders"}
_READERS = {r.key:r for r in READS if r.op != "search"}
_EXTRA = {"local.today":"My day", "local.reminders":"My reminders", "gmail.unread":"Unread mail"}
_RESERVED = re.compile(r"^(?:yes|no|ok|stop|cancel|disable|mute|start|open|close|allow|approve|deny|"
                       r"reject|confirm|delete|run|turn|send|buy|pay|call|switch|restart|shut|forget|"
                       r"remember|pause|resume|show|list|help|read|check|set|add|create|draft|when)\b")


def day(reminders_only=False):
    now = datetime.now().astimezone()
    rows = []
    due = 0
    for item in workstation.list_reminders():
        if item.get("done"):
            continue
        at = datetime.fromtimestamp(item["due_at"]).astimezone()
        if at.date() > now.date() and not reminders_only:
            continue
        due += int(at <= now)
        rows.append((at, "Reminder", app_reads.clean(item["text"])))
    notes = []
    if not reminders_only:
        for event in workstation.list_events():
            at = datetime.fromtimestamp(event["due_at"]).astimezone()
            if at.date() == now.date():
                rows.append((at, "Local calendar", app_reads.clean(event["title"])))
        if google_workspace.status()["configured"]:
            try:
                upcoming = google_workspace.list_items("calendar")["items"]
                for event in upcoming[:10]:
                    detail = event["detail"]
                    if not detail:
                        notes.append("One Google event has no date.")
                        continue
                    at = datetime.fromisoformat(detail).astimezone()
                    if at.date() == now.date():
                        rows.append((at, "Google Calendar", app_reads.clean(event["title"]), "T" not in detail))
                if len(upcoming) >= 10:
                    notes.append("Only the first ten Google events were checked.")
            except Exception:
                notes.append("I couldn't check Google Calendar. Test calendar access in Apps.")
    rows.sort(key=lambda r:r[0])
    next_timed = next((r[0] for r in rows if r[0] > now and (len(r) == 3 or not r[3])), None)
    scope = "open reminders" if reminders_only else "items for today, including overdue reminders"
    summary = f"I found {len(rows)} {scope}. {due} reminders are due."
    if next_timed:
        summary += f" Next up at {next_timed:%H:%M}."
    if notes:
        summary += " " + " ".join(notes)
    lines = [summary]
    for row in rows[:20]:
        label = "All day" if len(row) == 4 and row[3] else row[0].strftime("%a %d %b %H:%M")
        lines.append(f"{label} · {row[1]} · {row[2]}")
    if len(rows) > 20:
        lines.append("Showing the first twenty.")
    return result("\n".join(lines), "partial" if notes else "done", spoken=summary,
                  operation="personal.reminders" if reminders_only else "personal.day", count=len(rows))


def _step(command):
    line = normalize(canonical(command)).casefold()
    if line in _DAY or line in {"my day", "show my day"}:
        return "local.today"
    if line in _REMIND or line == "my reminders":
        return "local.reminders"
    if line in {"check my inbox", "check inbox", "show unread mail", "check unread mail", "check my email"}:
        return "gmail.unread"
    hit = match_read(line)
    if hit and not hit[1] and hit[0].key in _READERS:
        return hit[0].key
    return None


def _read(key):
    if key in ("local.today", "local.reminders"):
        answer = day(key == "local.reminders")
        if answer.status != "done":
            raise app_reads.Unavailable(answer.spoken)
        return answer.spoken
    if key == "gmail.unread":
        from .gmail import gmail_status
        imap, workspace = gmail_status()["configured"], google_workspace.status()["configured"]
        if imap == workspace:
            raise app_reads.Unavailable("Choose one connected mailbox.")
        return app_briefing._unread() if imap else app_briefing._workspace_unread()
    entry = _READERS[key]
    return entry.handler(entry.op, "").summary


def _label(key):
    return _EXTRA[key] if key in _EXTRA else _READERS[key].example


def _routine(memory, line):
    def reply(message, status="done", **kwargs):
        return result(message, status, operation="personal.routine", **kwargs)

    match = re.fullmatch(r"when i say ([a-z][a-z ]{2,39}?)(?:, | then |: )(.{3,300})", line)
    routines = memory.workspace_items(_KIND)
    if match:
        phrase, commands = match.groups()
        if (_RESERVED.search(phrase) or len(phrase.split()) < 2 or _step(phrase)
                or len(routines) >= 30 or any(row["name"] == phrase for row in routines)):
            return reply("Use a new two-word phrase like morning check. You can keep up to 30 routines.", "clarify")
        keys = [_step(c) for c in re.split(r"(?:, | and (?:then )?| then )", commands)]
        if not all(keys) or len(keys) > 4 or len(keys) != len(set(keys)):
            return reply("Choose up to four different read-only checks. Try 'Help with routines'.", "clarify")
        memory.save_workspace_item(_KIND, phrase, json.dumps(keys))
        return reply(f"Say “{phrase}” for " + ", ".join(map(_label, keys)) + ".")
    if line in {"list my routines", "show my routines", "what are my routines"}:
        return reply("\n".join(row["name"] for row in routines) or "No routines yet. Say 'help with routines'.",
                     spoken=f"You have {len(routines)} routines.", count=len(routines))
    forget = line.startswith("forget routine ")
    phrase = line.removeprefix("forget routine ")
    row = next((r for r in routines if r["name"] == phrase), None)
    if forget:
        if row and memory.remove_workspace_item(_KIND, row["id"]):
            return reply("I removed that routine.")
        return reply("I couldn't find that routine.", "failed")
    if not row:
        return None
    try:
        keys = json.loads(row["value"])
        if not isinstance(keys, list) or not 1 <= len(keys) <= 4 or any(
            not isinstance(k, str) or (k not in _READERS and k not in _EXTRA) for k in keys
        ):
            raise ValueError()
    except (TypeError, ValueError):
        return reply("That routine is invalid. Remove it and save a new one.", "failed")
    return _run(keys)


def _run(keys):
    passed, failed = app_briefing.collect({k:lambda k=k: _read(k) for k in keys})
    lines = [f"{_label(k)} · {passed.get(k, failed.get(k))}" for k in keys]
    return result("\n".join(lines), "failed" if not passed else "partial" if failed else "done",
                  operation="personal.routine", spoken=" ".join(lines), count=len(passed))


def _shopping(memory, line):
    from .private_text import mask_secrets
    change = re.fullmatch(r"(add|put|remove|cross off) (.{1,90}?) (to|on|from) (?:my |the )?shopping list", line, re.I)
    view = line.casefold() in ("shopping list", "show my shopping list", "what's on my shopping list",
                                "read my shopping list", "what do i need to buy")
    export = line.casefold() == "export my shopping list to excel"
    if not (change or view or export):
        return None
    def reply(text, state="done", **kwargs):
        return result(text, state, operation="personal.shopping", **kwargs)
    with memory._lock:
        items = memory.workspace_items("shopping")
        if change:
            name = change[2].strip()
            found = next((i for i in items if i["name"].casefold() == name.casefold()), None)
            if not name or mask_secrets(name) != name or not name[0].isalnum():
                return reply("Use a plain item name without credentials.", "clarify")
            if change[1].lower() in ("remove", "cross off"):
                if change[3].lower() != "from" or not found:
                    return reply("I need the exact item from your shopping list.", "clarify")
                if not memory.remove_workspace_item("shopping", found["id"]):
                    return reply("I couldn't remove that item.", "failed")
                return reply("Crossed that item off your shopping list.")
            if change[3].lower() == "from":
                return reply("Say 'add milk to my shopping list'.", "clarify")
            if found:
                return reply("That item is already on your shopping list.")
            if len(items) >= 100:
                return reply("Your shopping list is full. Cross off an item first.", "clarify")
            memory.save_workspace_item("shopping", name, "")
            return reply("Added to your shopping list.")
    if not items:
        return reply("Your shopping list is empty.")
    if export:
        from .config import DATA_DIR
        from uuid import uuid4
        try:
            from openpyxl import Workbook
            book = Workbook()
            sheet = book.active
            sheet.title = "Shopping"
            sheet.append(["Item", "Bought"])
            for item in reversed(items):
                sheet.append([item["name"], ""])
                sheet.cell(sheet.max_row, 1).data_type = "s"
            sheet.freeze_panes = "A2"
            sheet.column_dimensions["A"].width = 48
            folder = DATA_DIR / "artifacts"
            folder.mkdir(parents=True, exist_ok=True)
            target = folder / f"shopping-{uuid4().hex[:10]}.xlsx"
            book.save(target)
        except ImportError:
            return reply("The openpyxl package is missing. Install it for Excel export.", "failed")
        except (ValueError, OSError):
            return reply("I couldn't save the workbook. Check the artifacts folder.", "failed")
        return reply(f"Saved {target}", spoken="Your spreadsheet is in the artifacts folder.", count=len(items))
    summary = f"{len(items)} items on your shopping list."
    return reply("\n".join([summary, *(i["name"] for i in reversed(items))]),
                 spoken=summary, count=len(items))


def handle(memory, command):
    line = normalize(command).casefold().replace("’", "'")
    if "shopping list" in line or line == "what do i need to buy":
        return _shopping(memory, normalize(command).replace("’", "'"))
    if line in _DAY or line in _REMIND:
        return day(line in _REMIND)
    if len(line) <= 260 and re.match(r"^(check|show|list|read) ", line) and " and " in line:
        keys = [_step(part) for part in line.split(" and ")]
        if all(keys) and len(keys) <= 4 and len(keys) == len(set(keys)):
            return _run(keys)
    if re.fullmatch(r"[a-z][a-z ]{2,39}", line) or line.startswith(("when i say ", "forget routine ")):
        return _routine(memory, line)
    return None
