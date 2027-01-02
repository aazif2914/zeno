"""Turn current, scoped app reviews into immutable, single-use approvals."""

from __future__ import annotations

import re
import threading
import time

from . import app_changes, app_watch as watch, google_workspace as google
from .actions import ActionResult
from .app_watch import WatchError, _digest
from .mail_conversation import result

LABELS = {
    "task": "Create Inbox task",
    "google": "Create Google task",
    "report": "Save engagement report",
    "draft": "Create Gmail draft",
    "hold": "Put matching order on hold",
    "retry": "Retry app checks",
}


def options(review, state):
    role = review["agent"]
    choices = ["task"]
    if role == "guardian":
        return ["retry", "task"]
    if role == "marketer":
        choices.append("report")
    if role == "operator" and google._token():
        choices.append("google")
    if role == "sales":
        if (
            "monitor.customers" in review["tools_used"]
            and state["last"]["customers"]["value"]
            and google._token()
        ):
            choices.append("draft")
        if (
            "monitor.stock" in review["tools_used"]
            and "monitor.orders" in review["tools_used"]
            and state["last"]["orders"].get("matches") == 1
        ):
            choices.append("hold")
    return choices


def decorate(memory, view, state):
    view["prepare"] = state.get("prepare", False)
    for review in view["reviews"]:
        review["actions"] = [{"id": op, "label": LABELS[op]} for op in options(review, state)]
    view["assignments"] = memory.assignment_history()
    return view


def _snapshot(state, review):
    from .app_agents import SCOPES

    role = review["agent"]
    context = [
        state.get("session"),
        state["grants"],
        review,
        [(k, state["pending"].get(k), state["last"].get(k)) for k in SCOPES[role]],
    ]
    if role == "guardian":
        context.append(state.get("notice"))
    return _digest(context)


def sync(memory, revision, state):
    """Invalidate obsolete proposals. Optional automatic proposals never grant permission."""
    reviews = state.get("reviews", [])
    current = {r["agent"]: _snapshot(state, r) for r in reviews}
    memory.retire_assignments(revision, current)
    if memory.automation_paused() or not state.get("prepare"):
        return
    for review in reviews:
        try:
            propose(memory, review["agent"], "task", revision=revision, automatic=True)
        except WatchError:
            continue


def _current(memory, role, operation):
    from .agent_runtime import review_app_changes

    rev, state = memory.app_watch()
    accounts = watch._accounts()
    if not state.get("agents") or not state.get("grants") or watch._changed(state, accounts):
        raise WatchError("Enable monitoring and local reviews with the same connections first.")
    if state.get("lease", 0) > watch.time.time():
        raise WatchError("A check is running. Try again when it finishes.")
    review = next(
        (r for r in review_app_changes(state, memory.db_path.parent) if r["agent"] == role), None
    )
    if not review or operation not in options(review, state):
        raise WatchError(
            "No eligible review for that action. Check the specialist and app permissions in Inbox."
        )
    return rev, _snapshot(state, review), review, state, accounts


def _prepare(role, op, review, state, accounts):
    title = review["title"]
    text = "\n".join([review["action"], *review["evidence"]])
    prefix = f"{role.title()} · {LABELS[op]}"
    if op == "retry":
        return prefix + "\nRun one read-only cycle for all selected apps.", {}, None
    if op == "task":
        body = title + "\n" + text
        return prefix + " on this PC\n" + body, {"body": body}, None
    if op == "google":
        token = google._token()
        if not token:
            raise WatchError("Connect Google Workspace with Tasks write permission.")
        return (
            prefix + " in the default list of the connected Workspace account\n" + title + "\n" + text,
            {"title": title, "notes": text, "account": _digest(token)},
            token,
        )
    if op == "report":
        ig, token = accounts["instagram"]
        rows = watch.meta_api._get(
            f"/{ig}/media", {"fields": "id,comments_count", "limit": "5", "access_token": token}
        )["data"]
        if (
            not isinstance(rows, list)
            or len(rows) > 5
            or any(
                not r.get("id") or type(r.get("comments_count")) is not int or r["comments_count"] < 0
                for r in rows
            )
        ):
            raise WatchError("Instagram changed or returned incomplete data. Refresh the review.")
        by_id: dict[str, int] = {}
        for r in rows:
            by_id[str(r["id"])] = r["comments_count"]
        counts = list(by_id.values())
        if sum(counts) != state["last"]["instagram"]["value"]:
            raise WatchError("Instagram changed or returned incomplete data. Refresh the review.")
        report = [title, *review["evidence"]]
        report.extend(f"Post {i+1} (newest first) · {n} comments" for i, n in enumerate(counts))
        if counts:
            report.append(f"Most comments · post {counts.index(max(counts))+1} of {len(counts)}")
        body = "\n".join(report)
        return prefix + " on this PC\n" + body, {"body": body, "sample": _digest(rows)}, None
    if op == "hold":
        values = {k: watch._measure(k, accounts[k], True) for k in ("orders", "stock")}
        orders, _ = watch._correlate(values)
        if len(orders) != 1 or _digest(orders) != state["last"]["orders"]["matched"]:
            raise WatchError(
                "I need one current order with a matching stock conflict. Refresh the review."
            )
        target = str(orders[0])
        detail, stamp, cfg, key = app_changes._resolve("woocommerce", target, "on-hold")
        if cfg != accounts["orders"]:
            raise WatchError("The store changed. Request a new review.")
        change = dict(app="woocommerce", target=target, key=key, change="on-hold", stamp=stamp)
        return prefix + "\n" + detail + "\nStore notifications and stock rules may run.", change, None
    if op == "draft":
        addresses = set()
        hits, limited, skipped = watch._customer_matches(*accounts["customers"], matched_addresses=addresses)
        if (
            len(hits) != 1
            or len(addresses) != 1
            or len(hits[0][2]) != 1
            or skipped
            or limited
            or _digest(sorted(hits)) != state["last"]["customers"]["marker"]
        ):
            raise WatchError("I need one unambiguous sender and order. Check customer emails first.")
        token = google._token()
        draft = google.checked_draft(
            dict(
                to=addresses.pop(),
                subject="Your order enquiry",
                message="Thanks for getting in touch. Could you confirm your order number and what you need help with?",
            )
        )
        draft["review"] = app_changes._stamp(token, draft)
        detail = f"To {draft['to']}\nSubject: {draft['subject']}\n{draft['message']}"
        return (
            prefix + " in the connected Workspace account. No email will be sent.\n" + detail,
            draft,
            token,
        )
    raise WatchError("Unknown assignment.")


# Bound lock count while coalescing concurrent reads across app windows and bots.
# SQLite still arbitrates the actual insertion between processes.
_case_locks = tuple(threading.RLock() for _ in range(64))


def propose(memory, role, operation, *, revision=None, bot_id="", automatic=False):
    key = (memory.db_path.resolve(), role, operation)
    with _case_locks[hash(key) % len(_case_locks)]:
        return _propose(memory, role, operation, revision, bot_id, automatic)


def _propose(memory, role, operation, revision, bot_id, automatic):
    if memory.automation_paused():
        raise WatchError("Resume automation in Inbox first.")
    rev, snapshot, review, state, accounts = _current(memory, role, operation)
    if revision is not None and rev != revision:
        raise WatchError("The review changed. Refresh Inbox.")
    case = _digest([snapshot, operation])
    last = memory.last_assignment(case)
    if last and (automatic or (
        last["status"] not in ("failed","denied","expired","superseded") and
        (last["status"] != "pending" or last["expires"] > time.time())
    )):
        return _proposal_result(last["id"], last["status"])
    try:
        preview, args, _ = _prepare(role, operation, review, state, accounts)
    except WatchError:
        raise
    except Exception:
        raise WatchError(
            "I couldn't verify the target. Check the app in Connections and refresh Inbox."
        ) from None
    expires = int(time.time()) + 900
    # Never put the recipient, a bearer token or a raw provider response in bot output.
    if memory.automation_paused():
        raise WatchError("Resume automation in Inbox first.")
    payload = dict(snapshot=snapshot, parameters=_digest(args), bot_id=bot_id)
    aid, status = memory.request_assignment(
        rev, case, role, operation, preview, payload, expires, automatic, require_unpaused=True
    )
    return _proposal_result(aid, status)


def _proposal_result(aid, status):
    if status == "pending":
        message = f"Approval #{aid} required. Check the exact action in Inbox within 15 minutes."
        status = "waiting_approval"
    else:
        message = f"That request already exists as #{aid} ({status}). Check Agent activity in Inbox."
    answer = result(message, status, operation="agents.propose")
    answer.approval_id = aid
    return answer


def execute(memory, row, data):
    aid = row["id"]
    job = memory.assignment(aid)
    try:
        if not job or _digest([row["detail"], row["payload"]]) != job["fingerprint"]:
            raise WatchError("The proposal was edited. Request a new review.")
        role, op = job["role"], job["operation"]
        if data["bot_id"]:
            from .agent_bots import verify_worker

            verify_worker(memory.db_path.parent, data["bot_id"], role)
        if job["expires"] <= time.time():
            raise WatchError("The 15-minute approval expired. Request a new review.")
        rev, snapshot, review, state, accounts = _current(memory, role, op)
        if snapshot != data["snapshot"]:
            raise WatchError("The review changed. Check the latest update before approving.")
        detail, args, token = _prepare(role, op, review, state, accounts)
        if (
            detail != row["detail"]
            or _digest(args) != data["parameters"]
            or _current(memory, role, op)[:2] != (rev, snapshot)
            or time.time() >= job["expires"]
        ):
            raise WatchError("The target or permissions changed. Request a new review.")
    except WatchError as error:
        return ActionResult(str(error), "failed")
    except Exception:
        return ActionResult("I couldn't recheck the worker or target. No change attempted.", "failed")
    if op in ("task", "report"):
        if not memory.record_assignment(aid, args["body"]):
            return ActionResult("Local save failed.", "failed")
        label = "Inbox task" if op == "task" else "Engagement report"
        return ActionResult(f"{label} #{aid} saved on this PC. Open Agent activity in Inbox.", "done")
    if op == "retry":
        outcome = watch.poll(memory, force=True)
        if outcome == "checked":
            return ActionResult("All selected app checks succeeded.", "done")
        return ActionResult(
            "Some checks are still unavailable. Check Inbox.",
            "partial" if outcome == "partial" else "failed",
        )
    if op == "hold":
        return app_changes.execute(dict(args, expires=job["expires"]))
    try:
        if op == "google":
            response = google._request(
                "POST",
                google._ENDPOINTS["tasks"][0],
                access_token=token,
                json={"title": args["title"], "notes": args["notes"]},
            )
            if (
                isinstance(response.get("id"), str)
                and response["id"].strip()
                and response.get("title") == args["title"]
            ):
                return ActionResult("Google confirmed the task in your default list.", "done")
        if op == "draft":
            return ActionResult(google.create_draft(args), "done")
    except ValueError as error:
        if str(error).startswith(("Google rejected", "Google access or draft")):
            return ActionResult(
                "Google access changed or lacks write permission. Check Workspace.", "failed"
            )
    except Exception:
        pass
    return ActionResult(
        "The provider did not confirm the change. Check the app before retrying.", "partial"
    )


def delegate(brain, command):
    """Local explicit commands use the same dispatcher as tool-equipped agents."""
    from .agent_runtime import request_tool
    from .app_conversation import normalize

    match = re.fullmatch(
        r"(?:ask|have) (sales|operator|school|critic|trader|researcher|architect|creator|marketer)"
        r"(?: agent)?(?: to)?[,]? (.+)",
        normalize(command),
        re.I,
    )
    if not match:
        return None
    role, request = match[1].lower(), match[2]
    deal = re.fullmatch(
        r"(?:add|create) (?:a )?(?:crm )?deal (?:called |named )?(.{1,160}?) (?:for|worth) (\d{1,10}(?:\.\d{1,2})?)",
        request,
        re.I,
    )
    card = re.fullmatch(r"(?:add|create) (?:a )?flashcard (.+?) (?:\||answer) (.+)", request, re.I)
    note = re.fullmatch(r"save (?:a )?note (.{1,180}?) (?:\||saying) (.+)", request, re.I)
    decision = re.fullmatch(r"log (?:a )?decision (.+?) because (.+)", request, re.I)
    reminder = re.fullmatch(r"remind me in (\d{1,4}) minutes? to (.+)", request, re.I)
    if deal:
        tool, args = "crm_add_deal", dict(name=deal[1], value=float(deal[2]))
    elif card:
        tool, args = "study_cards", dict(action="add", question=card[1], answer=card[2])
    elif note:
        tool, args = "brain2_save", dict(title=note[1], content=note[2])
    elif decision:
        tool, args = "decision_log", dict(action="add", title=decision[1], rationale=decision[2])
    elif reminder and int(reminder[1]) > 0:
        tool, args = "add_reminder", dict(minutes=int(reminder[1]), text=reminder[2])
    else:
        return None
    try:
        receipt = request_tool(brain, role, tool, args)
    except ValueError:
        return result(
            "Check the specialist's permissions and the requested fields. No action queued.",
            "failed",
            operation="agents.delegate",
        )
    answer = result(str(receipt), receipt.status, operation="agents.delegate")
    answer.approval_id = receipt.approval_id
    return answer


def conversation(memory, command):
    from .app_conversation import normalize

    line = normalize(command).casefold()
    if line in (
        "show agent activity",
        "show agent results",
        "show agent tasks",
        "what did my agents do",
    ):
        rows = memory.assignment_history()
        if line == "show agent tasks":
            rows = [r for r in rows if r["operation"] == "task" and r["artifact"] and not r["closed_at"]]
        if not rows:
            return result("No matching agent activity.", operation="agents.activity")
        titles = [
            f"#{r['approval_id']} {r['role'].title()} · {r.get('tool') or LABELS[r['operation']]} · "
            + ("closed" if r["closed_at"] else r["status"])
            for r in rows
        ]
        return result("\n".join(titles), operation="agents.activity", spoken=titles[0], count=len(rows))
    match = re.fullmatch(
        r"(?:(?:ask|have) )?(operator|sales|guardian|marketer)(?: agent)?(?: to)?[,]? (.+)", line
    )
    if not match:
        return None
    role, request = match.groups()
    actions = {
        "create a task": "task",
        "create an inbox task": "task",
        "create a google task": "google",
        "prepare a customer draft": "draft",
        "create a gmail draft": "draft",
        "hold the matching order": "hold",
        "retry app checks": "retry",
        "save the engagement report": "report",
    }
    if request not in actions:
        return None
    try:
        return propose(memory, role, actions[request])
    except WatchError as error:
        return result(str(error), "clarify", operation="agents.propose")
