"""Thread-backed chat handler for Zeno Connect.

One persistent conversation thread per paired device, stored in the active
workspace Memory (so profile isolation applies). Recent turns are passed as
system context; the thread's pinned model (if any) is honored. Replies are
saved through Memory.save_turn, which redacts secrets on the way in.
"""

from __future__ import annotations

import re

_HISTORY_LIMIT = 8
_SYSTEM_CAP = 6000


def _private_reply(memory, device, line, owner_access, original=None):
    """Keep app data out of normal phone history and model context."""
    from .. import app_briefing, app_watch, gmail, google_workspace
    from ..app_changes import needs_desktop_review
    from ..app_conversation import match_read
    from ..mail_conversation import private_mail_request
    from ..meta_dm import is_private_command
    from ..suppliers import is_command as supplier_command

    from .. import shared_notes, business_brief, navigation
    from ..task_preview import goal
    from .. import review_sheet
    from .. import report_export
    if report_export.requested(original or line) or report_export.requested(line):
        return "Review report exports on your PC."
    from ..procedures import management
    from ..tool_builder import requested
    if requested(original or line) or requested(line) or line.lower().startswith(("skill run ", "skill draft ", "forge skill ")):
        return "Build and review personal tools on your PC."
    if (management(original or line) or management(line) or "resume desktop task" in line
            or line == "forget desktop corrections"
            or re.match(r"^(?:(?:list|show) (?:the )?buttons in |in [^,]+,\s*(?:verify account|click|press)\b"
                        r"|in .+(?:,\s*| )(?:click|press) .+\b(?:verify|confirm|wait for)\b"
                        r"|(?:click|press) .+\b(?:in|on)\b.+\b(?:verify|confirm|wait for)\b)", line)):
        return "Review desktop fixes on your PC."
    if review_sheet.requested(original or line) or review_sheet.requested(line):
        return "Review spreadsheet requests on your PC."
    if goal(original or line) or goal(line):
        return "Review private invoice and Windows plans on your PC."
    if navigation.requested(original or line) or navigation.history_requested(original or line):
        return "Request and review verified navigation on your PC."
    if business_brief.search_request(line) or business_brief.search_request(original or ""):
        return "Search saved memory and app samples privately on your PC."
    if business_brief.focus_request(line):
        return "Change brief priorities on your PC."
    if business_brief.requested(line) or business_brief.requested(original or ""):
        if memory is None or device.get("tier") not in ("control","dangerous") or not owner_access or not owner_access(device):
            return "Read the brief on the secured owner phone or PC."
        return str(business_brief.answer(memory))
    from ..app_roundup import parse as parse_roundup
    if parse_roundup(line) is not None:
        return "Open the combined checks or sales report on your PC for private details."
    if shared_notes.requested(line) or shared_notes.requested(original or ""):
        from ..extensions import enabled
        if (memory is None or device.get("tier") != "control" or not owner_access
                or not owner_access(device) or not enabled(memory, "sync")):
            return "Use the secured owner phone and enable Shared notes on the PC."
        return str(shared_notes.handle(memory, original or line, phone=True) or "Open Shared notes on the PC.")
    hit = match_read(line)
    inbox = line in {
        "check my inbox",
        "show unread mail",
        "check my gmail",
        "check my mail",
        "show unread emails",
        "show my inbox",
        "check imap inbox",
        "check workspace inbox",
    }
    monitoring = line in {
        "show app alerts",
        "show agent reviews",
        "show agent activity",
        "show my app alerts",
        "show agent results",
        "show agent tasks",
    }
    if not (hit or inbox or monitoring):
        if (
            private_mail_request(line)
            or is_private_command(line)
            or needs_desktop_review(line)
            or supplier_command(line)
            or re.match(
                r"(?:(?:ask|have) (?:operator|sales|school|critic|trader|guardian|marketer|architect|creator|researcher)"
                r"|import invoice|(?:check )?(?:margin|profit) (?:for )?(?:woocommerce )?order"
                r"|(?:show |make )?(?:my |a )?revision plan for|show (?:cash forecast|receivables)"
                r"|show (?:date )?corrections|exclude item|(?:correct|move|change) .+ from \d{4}"
                r"|paper scenario|receivables forecast|what invoices are due|(?:pause|resume) (?:all )?(?:automation|scheduled work))\b",
                line,
            )
        ):
            return "Open this request on the PC for private details and review."
        return None
    try:
        if device.get("tier") != "control" or not owner_access or not owner_access(device):
            return "Use the secured owner phone or open this request on the PC."
        if monitoring:
            return app_watch.conversation(memory, line).spoken
        if inbox:
            imap = gmail.gmail_status()["configured"]
            workspace = google_workspace.status()["configured"]
            if imap and workspace and line not in ("check imap inbox", "check workspace inbox"):
                return "Which inbox? Say check IMAP inbox or check Workspace inbox."
            if imap and line != "check workspace inbox":
                return app_briefing._unread()
            if workspace and line != "check imap inbox":
                return app_briefing._workspace_unread()
            return "Connect that inbox in Apps on the PC."
        entry, arg = hit
        count = entry.handler(entry.op, arg).count
        return f"{count} results. Open the PC for private details."
    except Exception:
        return "I couldn't verify that connection. Check Apps on the PC."


def make_thread_chat(memory, registry, command_router=None, owner_access=None):
    def handler(device, text: str) -> str:
        from ..providers.base import reply_budget
        from ..providers.router import call_brain
        from .phone_commands import parse_phone_command
        from ..conversation import private_input
        from ..actions import requires_local_review
        from ..app_conversation import normalize
        from ..assistant_router import canonical, clarify

        line = normalize(text).casefold()
        if private_input(text) or private_input(line) or requires_local_review(line):
            return "Manage credentials and approvals on the PC."
        from ..extensions import read_alias
        alias = read_alias(line)
        if re.search(r"[\u0b80-\u0bff]",line):
            from ..tamil import direct
            local = direct(line)
            if local is not None:
                return str(local)
        private = _private_reply(memory, device, normalize(canonical(alias)).casefold(), owner_access,
                                 alias if alias!=line else normalize(text))
        if private is not None:
            return private
        if alias!=line:
            return "Open this request on your PC."
        if clarify(line):
            return "Choose the precise app request in Apps on your PC."

        thread_id = int(device.get("thread_id") or 0)
        if not thread_id or memory.get_thread(thread_id) is None:
            thread_id = int(memory.create_thread()["id"])
            registry.set_thread_id(device["id"], thread_id)

        if command_router is not None and device.get("tier") == "control":
            parsed = parse_phone_command(text)
            if parsed:
                action, params = parsed
                try:
                    reply = str(command_router(device, action, params) or "").strip()
                except Exception:
                    reply = "Phone command could not be queued. Try again from the PC."
                if reply:
                    try:
                        memory.save_turn(text, reply, "connect", thread_id=thread_id)
                    except Exception:
                        pass  # persistence is best-effort; the reply still counts
                return reply

        history = memory.thread_turns(thread_id, limit=_HISTORY_LIMIT)
        system = None
        if history:
            joined = "\n".join(f"User: {t['text']}\nZeno: {t['reply']}" for t in history)
            system = "Conversation so far on this phone:\n" + joined + "\nContinue naturally as Zeno."
            if len(system) > _SYSTEM_CAP:
                system = system[-_SYSTEM_CAP:]

        model = memory.get_thread_model(thread_id) or None
        with reply_budget(32):
            result = call_brain(text, purpose="chat", text_only=True, system=system, model=model)
        reply = str(result.get("content") or "").strip()
        if reply:
            try:
                memory.save_turn(text, reply, "connect", thread_id=thread_id)
            except Exception:
                pass  # persistence is best-effort; the reply still counts
        return reply

    return handler
