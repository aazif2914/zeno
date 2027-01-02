"""Owner-reviewed date corrections. Only local edits and fresh proposals can result."""

from __future__ import annotations

from datetime import date, datetime
import json
import re
import time
import uuid

from . import content_queue, workstation
from .actions import ActionResult
from .app_changes import _stamp
from .mail_conversation import result
from .private_text import mask_secrets

KINDS = {
    "google_workspace_draft": ("subject", "message"),
    "outbound_email": ("subject", "body"),
    "post_social": ("caption",),
    "instagram_reply": ("text",),
}
FILES = {
    "calendar": ("calendar.json", "title"),
    "reminder": ("reminders.json", "text"),
    "campaign": ("content_queue.json", "content"),
}
PATTERN = re.compile(
    r"(?:correct|move|change) (.{2,80}?) from (\d{4}-\d\d-\d\d) to (\d{4}-\d\d-\d\d)(?: because (.{1,240}))?",
    re.I,
)
KIND = "date_correction"


def account_stamp(kind):
    if kind == "post_social":
        from .meta_dm import _cfg

        return _stamp(*_cfg())
    if kind == "outbound_email":
        import os

        return _stamp(
            *(os.getenv("ZENO_SMTP_" + key, "") for key in ("HOST", "PORT", "USER", "FROM", "PASS"))
        )
    return None


def _load(root, key):
    path = root / FILES[key][0]
    if path.is_symlink():
        raise ValueError()
    rows = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise ValueError()
    return rows


def _save(root, key, rows):
    path = root / FILES[key][0]
    pending = path.with_suffix(f".{uuid.uuid4().hex}.tmp")
    try:
        pending.write_text(json.dumps(rows, indent=2), encoding="utf-8")
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)


def _matches(subject, text):
    return re.search(r"(?<!\w)" + re.escape(subject) + r"(?!\w)", text, re.I)


def _replace(text, plan):
    return re.sub(r"(?<!\d)" + plan["old"] + r"(?!\d)", plan["new"], text)


def _edit(row, key, plan):
    field = FILES[key][1]
    text = row[field]
    if not _matches(plan["subject"], text) or row.get("done"):
        return None
    changed = dict(row)
    if key == "campaign":
        if row.get("status") not in ("pending_approval", "approved_ready"):
            return None
        changed[field] = _replace(text, plan)
        if changed[field] == text:
            return None
        changed["status"] = "pending_approval"
    else:
        before = datetime.fromtimestamp(row["due_at"])
        if before.date().isoformat() != plan["old"]:
            return None
        after = datetime.combine(date.fromisoformat(plan["new"]), before.time())
        if datetime.fromtimestamp(after.timestamp()) != after:
            raise ValueError()
        changed.update(due_at=after.timestamp())
        changed[field] = _replace(text, plan)
    return changed


def _collect(db, root, plan):
    items = []
    for key, (_, field) in FILES.items():
        for index, row in enumerate(_load(root, key)):
            if _edit(row, key, plan):
                items.append(
                    dict(
                        key=key,
                        index=index,
                        stamp=_stamp(row),
                        label=f"{key} · {mask_secrets(row[field])[:100]}",
                    )
                )
    for row in db.execute(
        "SELECT * FROM approvals WHERE status IN ('pending','approved','executing') ORDER BY id"
    ):
        if row["kind"] not in KINDS:
            continue
        body = json.loads(row["payload"])
        text = "\n".join(body.get(k, "") for k in KINDS[row["kind"]])
        if _matches(plan["subject"], text) and _replace(text, plan) != text:
            if row["status"] != "pending":
                raise ValueError()
            items.append(
                dict(
                    key=row["kind"],
                    aid=row["id"],
                    stamp=_stamp(row["kind"], row["payload"]),
                    label=f"{row['kind']} #{row['id']} · {mask_secrets(text)[:100]}",
                    account=account_stamp(row["kind"]),
                )
            )
    return items


def _preview(plan):
    lines = [f"{plan['subject']} · {plan['old']} → {plan['new']}", "Reason · " + plan["reason"]]
    for i, item in enumerate(plan["items"], 1):
        lines.append(f"{i}. " + ("Excluded · " if i in plan["excluded"] else "") + item["label"])
    return "\n".join(
        lines
        + [
            "Old requests are retired. Revised posts, emails and Google Calendar edits need separate approval."
        ]
    )


def _queue(db, plan):
    detail = _preview(plan)
    aid = db.execute(
        "INSERT INTO approvals(kind,detail,payload,created_at) VALUES(?,?,?,?)",
        (KIND, detail, json.dumps(plan), time.time()),
    ).lastrowid
    msg = f"Correction #{aid} needs your review in Inbox."
    turn = result(
        detail + f"\n{msg} To omit an item, say Exclude item 1 from correction {aid}.",
        "waiting_approval",
        spoken=msg,
        operation="changes.review",
    )
    turn.approval_id = aid
    return turn


def handle(memory, line):
    low = line.casefold()
    lookup = re.fullmatch(r"(?:when is|what is the date (?:of|for)) (.{2,80})", line, re.I)
    if lookup:
        with memory._lock:
            rows = memory.conn.execute(
                "SELECT id,status,payload FROM approvals WHERE kind=? AND status IN ('pending','done') ORDER BY id DESC",
                (KIND,),
            ).fetchall()
        for row in rows:
            revision = json.loads(row["payload"])
            if lookup[1].casefold() == revision["subject"].casefold():
                state = "Proposed" if row["status"] == "pending" else "Reviewed"
                return result(
                    f"{state} date for {revision['subject']} · {revision['new']} (correction #{row['id']}).",
                    operation="changes.lookup",
                )
    if low in ("show corrections", "show date corrections"):
        with memory._lock:
            rows = memory.conn.execute(
                "SELECT id,status,detail FROM approvals WHERE kind=? ORDER BY id DESC LIMIT 10", (KIND,)
            ).fetchall()
        return result(
            "\n\n".join(f"#{r['id']} · {r['status']}\n{r['detail']}" for r in rows)
            or "No date corrections yet.",
            spoken=f"{len(rows)} recent corrections.",
            operation="changes.history",
            count=len(rows),
        )
    veto = re.fullmatch(r"exclude item (\d{1,3}) from correction #?(\d{1,14})", line, re.I)
    include_calendar = low.endswith(" including google calendar")
    match = PATTERN.fullmatch(line[: -len(" including google calendar")] if include_calendar else line)
    if not (veto or match):
        if (
            low.startswith(("move ", "change ", "correct ")) and re.search(r"\bfrom \d{4}-", line)
        ) or low.startswith("exclude item "):
            return result(
                "Use Move Atlas launch from 2030-05-10 to 2030-05-17 because of a delay.",
                "clarify",
                operation="changes.review",
            )
        return None
    retired = []
    try:
        if mask_secrets(line) != line:
            raise ValueError()
        event = None
        if match and include_calendar:
            from .calendar_changes import prepare

            try:
                event = prepare(*match.groups()[:3])
            except Exception:
                return result(
                    "Check Workspace access and use the exact title of one non-recurring event you own. No edits made.",
                    "failed",
                    operation="changes.calendar",
                )
        with memory._lock, workstation._reminder_lock, content_queue.queue_lock, memory.conn as db:
            db.execute("BEGIN IMMEDIATE")
            if veto:
                index, aid = map(int, veto.groups())
                row = db.execute(
                    "SELECT payload FROM approvals WHERE id=? AND kind=? AND status='pending'",
                    (aid, KIND),
                ).fetchone()
                if not row:
                    raise ValueError()
                plan = json.loads(row["payload"])
                if (
                    not 1 <= index <= len(plan["items"])
                    or index in plan["excluded"]
                    or len(plan["excluded"]) + 1 == len(plan["items"])
                ):
                    return result(
                        "Choose a listed item, or deny the correction in Inbox to omit all.",
                        "clarify",
                        operation="changes.review",
                    )
                plan["excluded"].append(index)
                retired.append(aid)
            else:
                subject, old, new, reason = match.groups()
                if old == new or date.fromisoformat(new) < date.today():
                    raise ValueError()
                date.fromisoformat(old)
                plan = dict(
                    subject=subject, old=old, new=new, reason=reason or "Owner correction", excluded=[]
                )
                for pending in db.execute(
                    "SELECT id,payload FROM approvals WHERE kind=? AND status='pending'", (KIND,)
                ):
                    previous = json.loads(pending["payload"])
                    if previous["subject"].casefold() == subject.casefold() and previous["old"] == old:
                        return result(
                            f"Review or deny existing correction #{pending['id']} in Inbox first.",
                            "clarify",
                            operation="changes.review",
                        )
                plan["items"] = _collect(db, memory.db_path.parent, plan)
                if event:
                    plan["items"].append(event)
                if not plan["items"]:
                    return result(
                        "No matching local schedules, campaigns or pending drafts. Check the exact title and date.",
                        "clarify",
                        operation="changes.review",
                    )
                retired = [item["aid"] for item in plan["items"] if "aid" in item]
            for aid in retired:
                db.execute(
                    "UPDATE approvals SET status='superseded',decided_at=? WHERE id=? AND status='pending'",
                    (time.time(), aid),
                )
            turn = _queue(db, plan)
        for aid in retired:
            memory.finish_approval(aid, "superseded", f"Replaced by correction #{turn.approval_id}.")
        memory.audit(
            "owner", "date_correction", f"Review #{turn.approval_id} · {plan['old']} to {plan['new']}"
        )
        return turn
    except (ValueError, KeyError, TypeError, OSError, OverflowError):
        return result(
            "Check the dates, active requests and local records. A correction needs a current or future date and a pending review.",
            "failed",
            operation="changes.review",
        )


def _replacement(db, item, plan):
    row = db.execute(
        "SELECT * FROM approvals WHERE id=? AND status='superseded'", (item["aid"],)
    ).fetchone()
    if not row or _stamp(row["kind"], row["payload"]) != item["stamp"]:
        raise ValueError()
    data = json.loads(row["payload"])
    kind = row["kind"]
    if account_stamp(kind) != item.get("account"):
        raise ValueError()
    if item.get("account"):
        data["review_account"] = item["account"]
    if kind == "instagram_reply" and time.time() >= data["expires"]:
        raise ValueError()
    if kind == "google_workspace_draft":
        from .google_workspace import _token, checked_draft

        token = _token()
        if not token or data.get("review") != _stamp(token, checked_draft(data)):
            raise ValueError()
    for field in KINDS[kind]:
        data[field] = _replace(data[field], plan)
    if kind == "google_workspace_draft":
        data["review"] = _stamp(token, checked_draft(data))
    detail = (
        "Revised "
        + kind
        + " · "
        + (data.get("to") or data.get("image_url") or data.get("video_url") or "")
    )
    detail += "\n" + "\n".join(data[k] for k in KINDS[kind])
    if kind == "instagram_reply":
        detail = (
            f"Send revised Instagram reply to ID ending {data['recipient'][-4:]} (original expiry still applies)\n"
            + data["text"]
        )
    if data.get("attachment"):
        detail += "\nAttachment · " + data["attachment"]
    return db.execute(
        "INSERT INTO approvals(kind,detail,payload,created_at) VALUES(?,?,?,?)",
        (kind, mask_secrets(detail), json.dumps(data, sort_keys=True), time.time()),
    ).lastrowid


def execute(memory, plan):
    root = memory.db_path.parent
    original, edited, written, requests = {}, {}, [], []
    with memory._lock, workstation._reminder_lock, content_queue.queue_lock:
        try:
            with memory.conn as db:
                db.execute("BEGIN IMMEDIATE")
                # A new dependent request must appear in a new preview, never
                # slip into a batch the owner already reviewed.
                if any("aid" in match for match in _collect(db, root, plan)):
                    raise ValueError()
                for i, item in enumerate(plan["items"], 1):
                    if i in plan["excluded"]:
                        continue
                    key = item["key"]
                    if key == "google_event":
                        if time.time() >= item["expires"]:
                            raise ValueError()
                        requests.append(
                            db.execute(
                                "INSERT INTO approvals(kind,detail,payload,created_at) VALUES(?,?,?,?)",
                                (key, item["label"], json.dumps(item), time.time()),
                            ).lastrowid
                        )
                        continue
                    if key in KINDS:
                        requests.append(_replacement(db, item, plan))
                        continue
                    if key not in original:
                        original[key] = _load(root, key)
                        edited[key] = original[key].copy()
                    row = original[key][item["index"]]
                    change = _edit(row, key, plan)
                    if _stamp(row) != item["stamp"] or not change:
                        raise ValueError()
                    edited[key][item["index"]] = change
                for key, rows in edited.items():
                    if _load(root, key) != original[key]:
                        raise ValueError()
                    _save(root, key, rows)
                    written.append(key)
        except Exception:
            for key in reversed(written):
                try:
                    if _load(root, key) != edited[key]:
                        raise ValueError()
                    _save(root, key, original[key])
                except Exception:
                    return ActionResult(
                        "Partial correction. Check the local calendar, reminders and campaign queue before retrying.",
                        "partial",
                    )
            return ActionResult(
                "Correction stopped. Records or access changed, or a file was unavailable. Review the original items.",
                "failed",
            )
    count = len(plan["items"]) - len(plan["excluded"]) - len(requests)
    detail = f"Updated {count} local items. Nothing sent or published."
    if requests:
        detail += " New approvals required for " + ", ".join(f"#{i}" for i in requests) + "."
    return ActionResult(detail, "done")
