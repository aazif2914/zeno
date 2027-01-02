"""Private operator commands. Local calculations require explicit inputs and return no model context."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
import re

from .actions import ActionResult
from .mail_conversation import result
from .private_text import mask_secrets


def money(value, *, signed=False):
    if not re.fullmatch(r"-?\d{1,12}(?:\.\d{1,2})?", str(value)):
        raise ValueError("Use a monetary amount with at most two decimals.")
    n = Decimal(str(value))
    if not signed and n < 0:
        raise ValueError("Use a non-negative amount.")
    return n


def invoice_fields(line):
    # This import format treats the invoice total as tax inclusive.
    m = re.fullmatch(
        r"import invoice ([\w/-]{1,48}) (?:for|customer) (.{1,120}?) (?:total )?([a-z]{3}) (\S+) due (\d{4}-\d\d-\d\d)(?: tax (\S+))?",
        line,
        re.I,
    )
    if not m or mask_secrets(line) != line:
        raise ValueError(
            "Use Import invoice INV-42 for Northwind total USD 250 due 2030-05-10 tax 20. Tax is optional."
        )
    amount = money(m[4])
    tax = money(m[6]) if m[6] else None
    if amount <= 0 or (tax is not None and tax > amount):
        raise ValueError("Enter a positive total including tax. Tax cannot exceed the total.")
    return dict(
        customer=m[2].strip(),
        reference=m[1].upper(),
        amount=f"{amount:.2f}",
        due=date.fromisoformat(m[5]).isoformat(),
        currency=m[3].upper(),
        tax=None if tax is None else f"{tax:.2f}",
    )


def save_invoice(brain, data):
    try:
        iid, created = brain.suite.import_invoice(**data)
    except ValueError:
        return ActionResult("Conflicting invoice reference. No changes made. Check Invoices.", "failed")
    return ActionResult(
        (
            f"Invoice #{iid} saved."
            if created
            else f"Invoice #{iid} already recorded. No duplicate created."
        ),
        "done",
    )


def receivables(suite):
    rows = suite.receivables()
    today = date.today()
    sums = defaultdict(lambda: Decimal(0))
    unknown = 0
    for item in rows:
        if not item["currency"]:
            unknown += 1
            continue
        due = date.fromisoformat(item["due_date"])
        bucket = (
            "overdue"
            if due < today
            else "due within 30 days" if due <= today + timedelta(days=30) else "later"
        )
        sums[item["currency"], bucket] += money(item["amount"])
    lines = [f"{currency} {value:.2f} {bucket}" for (currency, bucket), value in sorted(sums.items())]
    if unknown:
        lines.append(f"{unknown} excluded because the currency is unknown.")
    if len({k[0] for k in sums}) > 1:
        lines.append("No exchange rates supplied. Currencies kept separate.")
    lines.append(
        f"Tax unknown on {sum(r['tax'] is None for r in rows)} invoices. These are amounts due, not guaranteed receipts."
    )
    return result(
        "\n".join(lines),
        spoken=f"You have {len(rows)} open invoices. The breakdown is on screen.",
        operation="finance.forecast",
        count=len(rows),
    )


def order_margin(line):
    from .ecommerce import woo_request

    m = re.fullmatch(
        r"(?:check )?(?:margin|profit) (?:for )?(?:woocommerce )?order #?([1-9]\d{0,17})(?: cost (\S+))?(?: shipping (\S+))?(?: fees (\S+))?",
        line,
        re.I,
    )
    if not m:
        raise ValueError(
            "Use Margin for order 17 cost 40 shipping 6 fees 2. Enter your actual costs in the order currency."
        )
    order = woo_request("orders/" + m[1])
    if str(order["id"]) != m[1] or not re.fullmatch("[A-Z]{3}", order["currency"]):
        raise ValueError("The order or its currency couldn't be verified.")
    cur = order["currency"]
    gross = money(order["total"])
    unknown = []
    lines = [f"Order #{m[1]} · total {cur} {gross:.2f}"]
    refunds = order.get("refunds")
    if not isinstance(refunds, list):
        unknown.append("refunds")
    else:
        refunded = sum((abs(money(row["total"], signed=True)) for row in refunds), Decimal(0))
        if refunded > gross:
            raise ValueError("Refunds exceed the original total. Check the order.")
        net = gross - refunded
        lines.append(f"Refunded {cur} {refunded:.2f} · remaining {cur} {net:.2f}")
    costs = Decimal(0)
    for field, value in zip(("product cost", "shipping cost", "fees"), m.groups()[1:]):
        if value is None:
            unknown.append(field)
        else:
            costs += money(value)
    if unknown:
        lines.append("Contribution unknown. Missing " + ", ".join(unknown) + ".")
    else:
        lines.append(f"Contribution before tax and overhead {cur} {net-costs:.2f}.")
    return result(
        "\n".join(lines), "partial" if unknown else "done", spoken=lines[-1], operation="store.margin"
    )


def revision_plan(suite, subject, today):
    def reply(message, status="clarify"):
        return result(message, status, operation="school.revision")

    chapters = [row for row in suite.syllabus_list() if row["subject"].casefold() == subject.casefold()]
    if not chapters:
        return reply("Add a chapter first with syllabus add <subject> | <chapter>.")
    pending = [row["chapter"] for row in chapters if row["status"] == "pending"]
    if not pending:
        return reply("You've covered every chapter in this subject.", "done")
    dates = {
        value for key, value in suite.syllabus_exams().items() if key.casefold() == subject.casefold()
    }
    if len(dates) != 1:
        return reply("Set one exam date with syllabus exam <subject> | <YYYY-MM-DD>.")
    exam = date.fromisoformat(dates.pop())
    days = (exam - today).days
    if days < 0:
        return reply("That exam date has passed. Update the date before replanning.")
    lines = [f"{chapters[0]['subject']} · exam {exam} · {len(pending)} chapters left"]
    if days == 0:
        lines.append("The exam is today. Review what you can before it starts.")
    for i, chapter in enumerate(pending):
        when = today + timedelta(days=i * days // len(pending))
        lines.append(f"{when} · {chapter}")
    return result("\n".join(lines), "done", spoken=". ".join(lines[:2]), operation="school.revision")


def compare_documents(files):
    from difflib import SequenceMatcher
    from .conversation import text_attachments

    operation = "documents.compare"
    if len(files) != 2:
        return result(
            "Use Compare beside the message box and select exactly two text files.",
            "clarify",
            operation=operation,
        )
    before, after = text_attachments(files)
    left, right = (doc["text"].splitlines() for doc in (before, after))
    if len(left) + len(right) > 5000:
        return result(
            "Choose two shorter excerpts with up to 5,000 lines combined.",
            "clarify",
            operation=operation,
        )
    changes = [op for op in SequenceMatcher(None, left, right).get_opcodes() if op[0] != "equal"]
    summary = "The text matches line by line."
    if changes:
        summary = (
            "I found one changed section."
            if len(changes) == 1
            else f"I found {len(changes)} changed sections."
        )
    lines = [
        summary,
        f"Before · {mask_secrets(before['name'])}",
        f"After · {mask_secrets(after['name'])}",
    ]
    for _, i, j, k, end in changes[:12]:
        for sign, source, start, stop in (("−", left, i, j), ("+", right, k, end)):
            for index in range(start, min(start + 3, stop)):
                text = mask_secrets(source[index])
                lines.append(f"{sign} L{index+1}  {text[:220]}" + ("…" if len(text) > 220 else ""))
            if stop - start > 3:
                lines.append(f"{sign} {stop-start-3} more lines")
    if len(changes) > 12:
        lines.append("Showing the first 12 changes.")
    return result("\n".join(lines), spoken=summary, operation=operation, count=len(changes))


def paper_scenario(line):
    """Fixed user inputs only. No quotes, broker requests or portfolio changes."""
    match = re.fullmatch(
        r"paper scenario (long|short) (\S+) (?:entry|at) (\S+) stop (\S+) target (\S+)"
        r" fees (\S+) slippage (\S+)(?: budget (\S+))?",
        line,
    )
    if not match:
        raise ValueError(
            "Use Paper scenario long 10 entry 100 stop 95 target 110 fees 2 slippage 1 budget 50. Enter total round-trip costs."
        )
    units, entry, stop, target, fees, slippage = map(money, match.groups()[1:7])
    direction = 1 if match[1] == "long" else -1
    downside = (entry - stop) * direction
    upside = (target - entry) * direction
    if min(units, entry, stop, target, downside, upside) <= 0:
        raise ValueError(
            "Enter positive units and prices with the stop on the loss side and the target on the gain side."
        )
    costs = fees + slippage
    loss = units * downside + costs
    gain = units * upside - costs
    summary = f"Paper scenario. Loss at the assumed stop {loss:.2f}. Net at target {gain:+.2f}."
    if match[8] is not None:
        budget = money(match[8])
        summary += (
            f" Over budget by {loss-budget:.2f}."
            if loss > budget
            else f" Within budget by {budget-loss:.2f}."
        )
    return result(
        summary + f"\nRound-trip costs {costs:.2f}. Assumes fills at those prices. No order placed.",
        spoken=summary,
        operation="paper.scenario",
    )


def handle(brain, text):
    from .app_conversation import normalize

    line = normalize(text)
    low = line.casefold()
    try:
        from . import corrections
        correction = corrections.handle(brain.memory, line)
        if correction is not None:
            return correction
        from . import suppliers
        supplier = suppliers.handle(brain, line)
        if supplier is not None:
            return supplier
        if low == "paper scenario" or low.startswith("paper scenario "):
            return paper_scenario(low)
        match = re.fullmatch(r"(?:show |make )?(?:my |a )?revision plan for (.+)", low)
        if match:
            return revision_plan(brain.suite, match[1], date.today())
        if low.startswith("import invoice "):
            data = invoice_fields(line)
            preview = (
                "Record invoice {reference} for {customer} · {currency} {amount} due {due}. ".format(
                    **data
                )
                + "Included tax "
                + (data["tax"] or "unknown")
                + "."
            )
            request = brain._request_approval("invoice_import", preview, data)
            answer = result(
                preview + "\n" + str(request),
                request.status,
                spoken=str(request),
                operation="finance.import",
            )
            answer.approval_id = request.approval_id
            return answer
        if low in (
            "show receivables",
            "show cash forecast",
            "receivables forecast",
            "what invoices are due",
        ):
            return receivables(brain.suite)
        if re.match(r"(?:check )?(?:margin|profit) (?:for )?(?:woocommerce )?order\b", low):
            return order_margin(line)
    except (ValueError, InvalidOperation) as exc:
        message = (
            str(exc)
            if type(exc) is ValueError
            and str(exc).startswith(("Use ", "Enter ", "The order", "Refunds exceed"))
            else "Check the date, amounts and provider data."
        )
        return result(message, "failed", operation="desk.validate")
    except Exception:
        return result(
            "I couldn't verify the records. Check the connection and try again.",
            "failed",
            operation="desk.read",
        )
    return None
