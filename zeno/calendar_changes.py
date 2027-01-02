"""Optional, separately reviewed moves of one owned, non-recurring primary calendar event."""

from datetime import date, datetime, timedelta, timezone
import re
import time
from zoneinfo import ZoneInfo

from . import google_workspace as google
from .actions import ActionResult
from .app_changes import _stamp
from .private_text import mask_secrets


def _shift(field, days):
    if field.get("date"):
        return {"date": (date.fromisoformat(field["date"]) + days).isoformat()}
    value = datetime.fromisoformat(field["dateTime"].replace("Z", "+00:00"))
    zone = field.get("timeZone")
    if not value.tzinfo or (not zone and value.utcoffset() != timedelta(0)):
        raise ValueError()
    tz = ZoneInfo(zone) if zone else timezone.utc
    local = value.astimezone(tz)
    if local.utcoffset() != value.utcoffset():
        raise ValueError()
    moved = local + days
    if moved.replace(fold=1).utcoffset() != moved.replace(fold=0).utcoffset():
        raise ValueError()
    return {"dateTime": moved.isoformat(), **({"timeZone": zone} if zone else {})}


def _start(row):
    return str(row["start"].get("date") or row["start"].get("dateTime"))[:10]


def prepare(subject, old, new):
    token = google._token()
    if not token:
        raise ValueError()
    day = date.fromisoformat(old)
    days = date.fromisoformat(new) - day
    url = google._ENDPOINTS["calendar"][0]
    found = google._request(
        "GET",
        url,
        access_token=token,
        params=dict(
            timeMin=f"{day-timedelta(days=1)}T00:00:00Z",
            timeMax=f"{day+timedelta(days=2)}T00:00:00Z",
            singleEvents="true",
            maxResults=100,
            q=subject,
            fields="nextPageToken,items(id,summary,start,end,etag,status,recurringEventId,organizer(self),attendees(email),attendeesOmitted,eventType)",
        ),
    )
    hits = [
        row
        for row in found["items"]
        if row.get("summary", "").casefold() == subject.casefold() and _start(row) == old
    ]
    if len(hits) != 1 or found.get("nextPageToken"):
        raise ValueError()
    event = hits[0]
    if (
        event.get("recurringEventId")
        or event.get("status") != "confirmed"
        or not event.get("etag")
        or event.get("eventType", "default") != "default"
        or event.get("attendeesOmitted")
        or event["organizer"].get("self") is not True
        or not re.fullmatch("[a-zA-Z0-9_-]+", event["id"])
    ):
        raise ValueError()
    change = {name: _shift(event[name], days) for name in ("start", "end")}
    guests = [a["email"] for a in event.get("attendees", []) if a.get("email")]
    dates = " – ".join(t.get("date") or t.get("dateTime") for t in change.values())
    label = f"Move Google Calendar event {subject} from {old} to {dates}. Notify all guests ({len(guests)} listed)."
    if guests:
        label += "\n" + ", ".join(mask_secrets(a) for a in guests)
    return dict(
        key="google_event",
        label=label,
        id=event["id"],
        etag=event["etag"],
        account=_stamp(token),
        patch=change,
        expires=int(time.time()) + 900,
    )


def _same_time(actual, expected):
    if "date" in expected:
        return actual.get("date") == expected["date"]
    return datetime.fromisoformat(actual["dateTime"].replace("Z", "+00:00")) == datetime.fromisoformat(
        expected["dateTime"]
    )


def execute(data):
    token = google._token()
    if not token or _stamp(token) != data["account"] or time.time() >= data["expires"]:
        return ActionResult(
            "Calendar access changed or the review expired. Check Calendar before retrying.", "failed"
        )
    url = google._ENDPOINTS["calendar"][0] + "/" + data["id"]
    try:
        response = google._request(
            "PATCH",
            url,
            access_token=token,
            if_match=data["etag"],
            params={"sendUpdates": "all"},
            json=data["patch"],
        )
        if (
            response["id"] == data["id"]
            and response["status"] == "confirmed"
            and all(_same_time(response[k], v) for k, v in data["patch"].items())
        ):
            return ActionResult(
                "Google confirmed the new event time. Guest delivery is unverified.", "done"
            )
    except ValueError as exc:
        if "412" in str(exc):
            return ActionResult(
                "Calendar event changed after review. Check it before trying again.", "failed"
            )
        if str(exc).startswith("Google rejected"):
            return ActionResult("Check Google Calendar write permissions in Apps.", "failed")
    except Exception:
        pass
    return ActionResult("Google didn't confirm this move. Check Calendar before retrying.", "partial")
