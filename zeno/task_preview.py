"""Local plans for supported requests. No connector, model or UI access."""
import re

from .app_conversation import normalize
from .mail_conversation import result
from .private_text import mask_secrets


_PREFIX = re.compile(
    r"(?:(?:show|give|tell)(?: me)? (?:a |the |your )?(?:plan|steps) (?:for|to) "
    r"|(?:preview|plan)(?: the steps for)?[,:]? |how would you )(.+)", re.I)
_VERBS = {"comparing": "compare", "finding": "find", "checking": "check",
          "reconciling": "reconcile", "reviewing": "review"}


def goal(text):
    """Reserve invoice comparison and explicit Windows preview requests."""
    hit = _PREFIX.fullmatch(normalize(text))
    if not hit:
        return None
    line = hit[1]
    from .report_export import requested
    if requested(line):
        return "export", line
    verb, _, rest = line.partition(" ")
    if verb.lower() in _VERBS:
        line = _VERBS[verb.lower()] + " " + rest
    if re.search(r"\binvoice\b", line, re.I) and re.search(r"\b(?:po|purchase order)\b", line, re.I):
        return "invoice", line
    if re.match(r"(?:in|click|press) ", line, re.I) and re.search(r"\b(?:click|press)\b", line, re.I):
        return "desktop", line
    return None


def _show(title, steps, next_action, spoken):
    lines = [f"Preview · {title}", "No actions taken."]
    for number, (action, need, proof) in enumerate(steps, 1):
        lines.extend([f"{number}. {action}", f"   Needs {need}. Check {proof}."])
    lines.append(next_action)
    return result("\n".join(lines), "preview", operation="task.preview",
                  spoken=spoken, count=len(steps))


def _invoice(line):
    from .invoice_compare import query
    match = query(line)
    if not match:
        raise ValueError("Try “Show me the plan for comparing yesterday’s Northwind invoice with the purchase order” using the supplier’s name.")
    source, after, before = match.groups()
    supplier = after or before
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 .'-]{0,79}", supplier):
        raise ValueError("Use a plain supplier name. I haven't opened any mail.")
    mailbox = {"imap":"IMAP", "workspace":"Workspace"}.get((source or "").lower(), "Gmail or Workspace")
    steps = [
        ("Identify the supplier and mailbox", f"read access to {mailbox}",
         "the account, exact sender name and yesterday’s local sent date. If two accounts fit, ask which one"),
        ("Select one invoice", "one plain-text invoice in the inbox",
         "the reference. Ask which distinct invoice to use. Stop for manual review on duplicate references"),
        ("Find the local purchase order", "the exact PO reference",
         "the supplier, SKU and currency in this workspace. Stop if they differ"),
        ("Recalculate the difference", "quantities, unit prices and a consistent total",
         "the billed and ordered totals and the difference in units and money"),
        ("Show a private report", "both verified references",
         "that each figure is backed by the message or order. No messages, payments or stock changes"),
    ]
    return _show(f"{supplier} · yesterday’s invoice", steps,
                 f"Access, records and amounts are unknown. To check them, ask “{line}”.",
                 "I’ve laid out five checks on screen. I haven’t opened your mail or looked up the order.")


def _desktop(line):
    from .desktop_tasks import parse_target
    plan = parse_target(line)
    if not plan:
        raise ValueError("Try “Preview: In Demo, press Start and verify Ready”.")
    window, pairs, account = plan
    steps = []
    for i, (button, label) in enumerate(pairs):
        need = "your approval, one matching window and one enabled button"
        if account:
            need += f" with the account label “{account}” visible"
        if i:
            need += f" after “{pairs[i-1][1]}”"
        steps.append((f"Press “{button}”", need, f"that “{label}” appears as a unique status label"))
    return _show(f"Windows · {window}", steps,
                 "Controls are unchecked. Ask for the task without “preview” to review the exact buttons and any saved corrections.",
                 "The proposed steps are on screen. I haven’t inspected the window or pressed anything.")


def render(request, *, attachments=False):
    kind, line = request
    try:
        if attachments or mask_secrets(line) != line:
            raise ValueError("Ask for a preview without files or credentials.")
        if kind == "export":
            return _show("Local Exporter", [
                ("Review the job and destination", "one Local Exporter window", "reports/report.md in this workspace"),
                ("Export directly on version 2 or check service, refresh, resume and check status on version 1", "PC approval", "each new status"),
                ("Reopen the file", "fresh Markdown", "the exact approved job ID")],
                f"To review the live target, ask “{line}”.",
                "I've shown the export plan. I haven't inspected the window or written a file.")
        return _invoice(line) if kind == "invoice" else _desktop(line)
    except ValueError as exc:
        return result(str(exc), "clarify", operation="task.preview",
                      spoken="I need a clearer request. There's an example on screen.")
