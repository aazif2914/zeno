"""A user-requested, bounded read of relevant connected accounts. No background activation."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass
from datetime import datetime
from threading import BoundedSemaphore

from . import app_reads, ecommerce, gmail, google_workspace, mail_reader, meta_api
from .mail_conversation import result

# The interaction deadline is shorter than some HTTP timeouts. Outstanding reads
# finish on their own with no access to a conversation, database or voice player.
_POOL = ThreadPoolExecutor(max_workers=7, thread_name_prefix="app-brief")
_CAPACITY = BoundedSemaphore(7)
DEADLINE = 15
PHRASES = frozenset(
    {
        "give me my daily briefing",
        "give me a daily briefing",
        "daily briefing",
        "brief me on my apps",
        "check my connected apps",
        "morning briefing",
        "what needs my attention",
        "what needs my attention today",
        "app briefing",
    }
)


@dataclass(frozen=True)
class Snapshot:
    sections: tuple[tuple[str, str], ...]
    spoken: str
    status: str


def unread_snapshot(cfg) -> tuple[int, list[tuple[int | str, int]]]:
    with mail_reader._mailbox(cfg) as (client, epoch):
        status, data = client.uid("search", None, "UNSEEN")
        if status != "OK" or not data or not isinstance(data[0], bytes):
            raise ValueError("No unread count.")
        raw_ids = data[0].split()
        if not all(uid.isdigit() for uid in raw_ids):
            raise ValueError("Invalid IDs.")
        ep_key: int | str = int(epoch) if isinstance(epoch, bytes) and epoch.isdigit() else str(epoch)
        unique = sorted({(ep_key, int(uid)) for uid in raw_ids})
        return len(unique), unique


def unread_count(cfg):
    return unread_snapshot(cfg)[0]


def _unread():
    return _count(unread_count(gmail._cfg()))


def _workspace_unread():
    url = google_workspace._ENDPOINTS["gmail"][0].rsplit("/", 1)[0]
    count = google_workspace._request("GET", url + "/labels/INBOX", params={"fields": "messagesUnread"})[
        "messagesUnread"
    ]
    if type(count) is not int or count < 0:
        raise ValueError("No unread count.")
    return _count(count)


def _count(n):
    return f"{n} unread {'message' if n == 1 else 'messages'} in your inbox."


def _plan():
    tasks = {}
    workspace = google_workspace.status()["configured"]
    if gmail.gmail_status()["configured"]:
        tasks["Gmail IMAP"] = _unread
    elif workspace:
        tasks["Workspace Gmail"] = _workspace_unread
    if workspace:
        tasks["Calendar"] = lambda: app_reads.workspace("calendar", "").summary
        tasks["Google Tasks"] = lambda: app_reads.workspace("tasks", "").summary
    if ecommerce.store_connection()["configured"]:
        tasks["WooCommerce"] = lambda: app_reads.store("processing", "").summary
    if meta_api.configured():
        tasks["Instagram"] = lambda: app_reads.instagram("profile", "").summary
    return tasks


def _release(_):
    _CAPACITY.release()


def collect(tasks):
    """Bound concurrent provider reads, returning only fixed failure descriptions."""
    pending = {}
    for label, check in tasks.items():
        if _CAPACITY.acquire(blocking=False):
            try:
                pending[label] = _POOL.submit(check)
            except RuntimeError:
                _CAPACITY.release()
                continue
            pending[label].add_done_callback(_release)
    done, outstanding = wait(pending.values(), timeout=DEADLINE)
    for future in outstanding:
        future.cancel()
    values, failures = {}, {}
    for label in tasks:
        future = pending.get(label)
        if future is None:
            note = "Busy. Try again shortly."
        elif future not in done:
            note = "Timed out."
        elif future.cancelled() or future.exception() is not None:
            note = "Couldn't verify access. Test this service in Apps."
        else:
            values[label] = future.result()
            continue
        failures[label] = note
    return values, failures


def run(previous=None):
    tasks = _plan()
    if not tasks:
        return (
            result(
                "Connect Gmail, Google Workspace, WooCommerce or Instagram in Apps for this briefing.",
                "clarify",
                operation="apps.briefing",
            ),
            None,
        )
    values, failures = collect(tasks)
    sections = [(label, values.get(label, failures.get(label))) for label in tasks]
    passed = list(values.values())
    missing = len(tasks) - len(passed)
    status = "failed" if not passed else "partial" if missing else "done"
    summary = " ".join(passed)
    if missing:
        summary += f" {missing} {'check was' if missing == 1 else 'checks were'} unavailable."
    if previous:
        prior = dict(previous.sections)
        current = dict(sections)
        changes = [
            key for key in dict.fromkeys([*prior, *current]) if prior.get(key) != current.get(key)
        ]
        if changes:
            summary = "Changed since the last check — " + ", ".join(changes) + ". " + summary
        elif not missing:
            summary = "The checked figures are unchanged."
    summary = summary.strip()
    view = Snapshot(tuple(sections), summary, status)
    lines = [f"{label} · {note}" for label, note in sections]
    title = f"{len(passed)} of {len(tasks)} checks passed at {datetime.now():%H:%M}."
    if previous:
        title += " " + (
            "Changed · " + ", ".join(changes)
            if changes
            else "Same reported results." if not missing else "Some checks remain unavailable."
        )
    answer = result(
        "\n".join([title, *lines]), status, spoken=summary, operation="apps.briefing", count=len(passed)
    )
    return answer, view
