"""Opt-in desktop app monitoring. Keep only aggregate metrics and opaque change markers."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import re
import secrets
import time

from . import app_briefing, ecommerce, gmail, google_workspace, meta_api

INTERVAL = 600
LEASE = 60
LABELS = {
    "mail": "Gmail unread",
    "customers": "Unread senders matching order emails",
    "calendar": "Meetings starting within 30 minutes",
    "tasks": "Google tasks due today or overdue",
    "orders": "Processing orders",
    "stock": "Out-of-stock products",
    "instagram": "Comments on recent posts",
}
COMMANDS = {
    "mail": "Show unread mail",
    "customers": "Check customer emails",
    "calendar": "Check my Google Calendar",
    "tasks": "Show my Google Tasks",
    "orders": "Check processing orders",
    "stock": "Show out of stock products",
    "instagram": "Check Instagram engagement",
}


class WatchError(ValueError):
    """A fixed local error that can be shown to the owner."""


def _digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def _accounts():
    """Each read is pinned to the same credential snapshot used to authorize its baseline."""
    mail = gmail._cfg()
    token = google_workspace._token()
    shop = ecommerce._store_cfg()
    ig = (meta_api._ig_user_id(), meta_api.resolve_key("meta"))
    accounts = {}
    if mail.get("user") and mail.get("password"):
        accounts["mail"] = ("imap", mail)
    elif token:
        accounts["mail"] = ("workspace", token)
    if token:
        accounts.update(calendar=token, tasks=token)
    if all(shop.get(k) for k in ("site_url", "consumer_key", "consumer_secret")):
        accounts.update(orders=shop, stock=shop)
        if accounts.get("mail", (None,))[0] == "imap":
            accounts["customers"] = (mail, shop)
    if all(ig):
        accounts["instagram"] = ig
    return accounts


def _metric(value, ids=None, more=False):
    if type(value) is not int or value < 0:
        raise ValueError("Invalid count")
    return dict(value=value, marker=_digest(sorted(ids)) if ids is not None else "", more=bool(more))


def _local_date(ts: float):
    return datetime.fromtimestamp(ts).date()


_DUE_MIDNIGHT_RE = re.compile(r"\d{4}-\d{2}-\d{2}(?:T00:00:00(?:\.0+)?(?:Z|\+00:00))?")


def _task_is_due(due: str, now: float) -> bool:
    """Compare Google Tasks due strings consistently (UTC midnight date vs timed instant)."""
    raw = str(due or "").strip()
    if not raw:
        return False
    today = _local_date(now)
    if _DUE_MIDNIGHT_RE.fullmatch(raw):
        return datetime.fromisoformat(raw[:10]).date() <= today
    parsed = datetime.fromisoformat(raw)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone().date() <= today


def _event_ts(raw: str) -> float:
    parsed = datetime.fromisoformat(raw)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.timestamp()


def _measure(key, account, detailed=False):
    if key == "customers":
        hits, more, skipped = _customer_matches(*account)
        metric = _metric(len(hits), hits, more)
        metric["unknown"] = skipped
        return metric
    if key == "mail":
        kind, cfg = account
        if kind == "imap":
            count, uids = app_briefing.unread_snapshot(cfg)
            return _metric(count, uids)
        endpoint = google_workspace._ENDPOINTS["gmail"][0].rsplit("/", 1)[0]
        data = google_workspace._request(
            "GET", endpoint + "/labels/INBOX", access_token=cfg, params={"fields": "messagesUnread"}
        )
        return _metric(data["messagesUnread"])
    if key in ("orders", "stock"):
        path = "orders?status=processing" if key == "orders" else "products?stock_status=outofstock"
        fields = "id,line_items,total,currency" if key == "orders" and detailed else "id"
        rows = ecommerce.woo_request(path + "&per_page=50&_fields=" + fields, config=account)
        if not isinstance(rows, list) or any(type(r.get("id")) is not int for r in rows):
            raise ValueError("Invalid store response")
        ids = {r["id"] for r in rows}
        metric = _metric(len(ids), ids, len(rows) == 50)
        if detailed:
            if key == "orders":
                metric["_amounts"] = {row["id"]: (row.get("total"),row.get("currency")) for row in rows}
                metric["_lines"] = {row["id"]: _products(row.get("line_items")) for row in rows}
            else:
                metric["_ids"] = ids
        return metric
    if key == "instagram":
        ig, token = account
        data = meta_api._get(
            f"/{ig}/media", {"fields": "id,comments_count", "limit": "5", "access_token": token}
        )
        rows = data["data"]
        if not isinstance(rows, list) or any(
            type(r.get("comments_count")) is not int or r["comments_count"] < 0 or not r.get("id")
            for r in rows
        ):
            raise ValueError("Missing comment counts")
        by_id: dict[str, int] = {}
        for r in rows:
            by_id[str(r["id"])] = r["comments_count"]
        return _metric(sum(by_id.values()), sorted(by_id.items()), len(rows) == 5)
    url, field = google_workspace._ENDPOINTS[key]
    now = time.time()
    if key == "calendar":
        params = {
            "singleEvents": "true",
            "orderBy": "startTime",
            "maxResults": 50,
            "fields": "kind,items(id,start,end,status),nextPageToken",
            "timeMin": datetime.fromtimestamp(now, timezone.utc).isoformat(),
            "timeMax": datetime.fromtimestamp(now + 1800, timezone.utc).isoformat(),
        }
    else:
        params = {
            "showCompleted": "false",
            "maxResults": 50,
            "fields": "kind,items(id,due),nextPageToken",
        }
    data = google_workspace._request("GET", url, access_token=account, params=params)
    if not isinstance(data, dict) or not (field in data or data.get("kind")):
        raise ValueError("No workspace result")
    seen_ids: dict[str, tuple] = {}
    timed_spans: list[tuple[float, float, str]] = []
    for row in data.get(field, []):
        if not isinstance(row, dict) or not row.get("id"):
            continue
        rid = str(row["id"])
        if key == "tasks":
            due = row.get("due")
            if due and _task_is_due(due, now):
                seen_ids[rid] = (rid, due)
        else:
            if row.get("status") == "cancelled":
                continue
            start_obj = row.get("start")
            if not isinstance(start_obj, dict):
                continue
            starts = start_obj.get("dateTime")
            if not starts:
                continue
            s_ts = _event_ts(starts)
            if now <= s_ts <= now + 1800:
                seen_ids[rid] = (rid, starts)
                end_obj = row.get("end")
                ends = end_obj.get("dateTime") if isinstance(end_obj, dict) else None
                if ends:
                    e_ts = _event_ts(ends)
                    if e_ts > s_ts:
                        timed_spans.append((s_ts, e_ts, rid))
    ids = list(seen_ids.values())
    metric = _metric(len(ids), ids, data.get("nextPageToken"))
    if key == "calendar":
        starts = sorted({int(_event_ts(start)) for _, start in ids})
        metric["starts"] = starts
        metric["prepare"] = [t for t in starts if t - 600 <= now]
        if timed_spans:
            unique_spans = sorted({rid: (s, e) for s, e, rid in timed_spans}.items(), key=lambda x: x[1])
            overlaps = []
            for i in range(len(unique_spans)):
                id_a, (sa, ea) = unique_spans[i]
                for j in range(i + 1, len(unique_spans)):
                    id_b, (sb, _) = unique_spans[j]
                    if sb >= ea:
                        break
                    overlaps.append(tuple(sorted((id_a, id_b))))
            metric["conflicts"] = len(overlaps)
            metric["conflict_digest"] = _digest(sorted(overlaps))
    return metric


def _customer_matches(mail, shop, matched_addresses=None):
    """Compare only in memory. Never use an address from one provider as a query at another."""
    import email
    from email import policy
    from .mail_reader import _mailbox, _bytes

    rows = ecommerce.woo_request(
        "orders?status=processing&per_page=50&_fields=id,billing.email", config=shop
    )
    if not isinstance(rows, list):
        raise ValueError("Missing order sample")
    orders, skipped = {}, 0
    for item in rows:
        address = (item.get("billing") or {}).get("email")
        if type(item.get("id")) is not int or not isinstance(address, str) or address.count("@") != 1:
            skipped += 1
            continue
        orders.setdefault(address.strip().casefold(), set()).add(item["id"])
    if skipped and not orders:
        raise ValueError("Billing addresses unavailable")
    hits = []
    with _mailbox(mail) as (client, epoch):
        status_code, data = client.uid("search", None, "UNSEEN")
        if status_code != "OK" or not data or not isinstance(data[0], bytes):
            raise ValueError("Missing unread sample")
        ids = list(dict.fromkeys(data[0].split()))
        for uid in ids[-10:]:
            if not uid.isdigit():
                raise ValueError("Invalid unread reference")
            code, parts = client.uid("fetch", uid, "(BODY.PEEK[HEADER.FIELDS (FROM)])")
            if code != "OK":
                raise ValueError("Missing sender")
            headers = email.message_from_bytes(_bytes(parts), policy=policy.default).get_all("From", [])
            if len(headers) != 1 or headers[0].defects or len(headers[0].addresses) != 1:
                skipped += 1
                continue
            sender = headers[0].addresses[0].addr_spec.casefold()
            if sender in orders:
                hits.append((int(epoch), int(uid), sorted(orders[sender])))
                if matched_addresses is not None:
                    matched_addresses.add(sender)
    return hits, len(rows) == 50 or len(ids) > 10, skipped


def customer_view():
    from .app_reads import Unavailable, View

    account = _accounts().get("customers")
    if not account:
        raise Unavailable("Connect both Gmail IMAP and WooCommerce in Apps for this comparison.")
    hits, more, skipped = _customer_matches(*account)
    summary = (
        "One unread message has a sender matching an order email."
        if len(hits) == 1
        else f"I found {len(hits)} unread messages with senders matching order emails in this sample."
    )
    if more:
        summary += " More items are available."
    if skipped:
        summary += f" {skipped} records lacked a usable address."
    details = []
    for _, _, orders in reversed(hits):
        possible = ", ".join(f"#{value}" for value in orders)
        details.append(
            "Possible orders " + possible + ". Verify the sender and subject before replying."
        )
    return View(summary, tuple(details), len(hits))


def _products(lines):
    if not isinstance(lines, list) or not lines:
        return None
    products = set()
    for item in lines:
        if not isinstance(item, dict):
            return None
        # Do not substitute a variable product's parent for a specific variant.
        product = item.get("variation_id") or item.get("product_id")
        if type(product) is not int or product <= 0:
            return None
        products.add(product)
    return products


def _correlate(values):
    """Strip transient identifiers even if only one provider read succeeded."""
    orders = values.get("orders", {})
    orders.pop("_amounts", None)
    lines = orders.pop("_lines", None)
    unavailable = values.get("stock", {}).pop("_ids", None)
    if lines is None or unavailable is None:
        return None
    matches = sorted(order for order, ids in lines.items() if ids and ids & unavailable)
    return matches, sum(ids is None for ids in lines.values())


def fulfillment():
    from .app_reads import Unavailable, View

    store = ecommerce._store_cfg()
    if not ecommerce.store_connection()["configured"]:
        raise Unavailable("Connect WooCommerce in Apps to check fulfillment.")
    values, failures = app_briefing.collect(
        {k: (lambda key=k: _measure(key, store, True)) for k in ("orders", "stock")}
    )
    match = _correlate(values)
    if failures or match is None:
        raise Unavailable("I couldn't verify both orders and stock. Check WooCommerce access.")
    orders, unknown = match
    summary = (
        "One processing order includes an item listed out of stock."
        if len(orders) == 1
        else f"{len(orders)} processing orders match out-of-stock item IDs in this sample."
    )
    if unknown:
        summary += f" I had insufficient item information for {unknown} of the orders."
    summary += " Checked up to 50 orders and 50 unavailable products. Confirm stock before shipping."
    return View(summary, tuple(f"Order #{order}" for order in orders), len(orders))


def _changed(state, accounts):
    return any(
        k not in accounts or _digest(accounts[k]) != fingerprint
        for k, fingerprint in state.get("grants", {}).items()
    )


def _stop(message=""):
    return {"issue": message}


def status(memory):
    from .agents import is_agent_enabled
    from .agent_assignments import decorate, sync

    rev, state = memory.app_watch()
    accounts = _accounts()
    if state.get("grants") and _changed(state, accounts):
        state = _stop("Connection changed. Choose apps again to restart monitoring.")
        if memory.save_app_watch(rev, state):
            rev += 1
            sync(memory, rev, state)
    now = time.time()
    hours = state.get("nights", True)
    snoozed = _active_snoozed(state, now)
    visible_keys = sorted(k for k in state.get("pending", {}) if k not in snoozed)
    notice = state.get("notice")
    if notice is None and visible_keys:
        notice = _digest(["unsnoozed", visible_keys, state.get("checked")])[:20]
    view = {
        "paused": memory.automation_paused(),
        "revision": rev,
        "enabled": bool(state.get("grants")),
        "selected": list(state.get("grants", {})),
        "sources": [
            {"id": k, "label": name, "available": k in accounts, "command": COMMANDS[k]}
            for k, name in LABELS.items()
        ],
        "nights": hours,
        "quiet": hours and not 8 <= datetime.now().hour < 22,
        "agents": state.get("agents", False),
        "checked": state.get("checked"),
        "next": state.get("next"),
        "busy": state.get("lease", 0) > now,
        "issue": state.get("issue", ""),
        "failed": state.get("failed", []),
        "counts": {
            k: {
                "value": v["value"],
                "more": v["more"],
                "skipped": v.get("unknown", 0) if k == "customers" else 0,
                **({"conflicts": v["conflicts"]} if k == "calendar" and "conflicts" in v else {}),
            }
            for k, v in state.get("last", {}).items()
        },
        "pending": list(state.get("pending", {}).values()),
        "snoozed": snoozed,
        "notice": notice,
        "reviews": [
            row
            for row in state.get("reviews", [])
            if is_agent_enabled(row["agent"], data_dir=memory.db_path.parent)
        ],
    }
    return decorate(memory, view, state)


def _active_snoozed(state, now):
    return {
        k: v for k, v in (state.get("snoozed") or {}).items()
        if type(v) in (int, float) and v > now
    }


def _apply(state, values, failures, now):
    previous_errors = state.get("failed", [])
    raw_snoozed = state.get("snoozed") or {}
    snoozed = _active_snoozed(state, now)
    expired_pending = any(k in state.get("pending", {}) for k in raw_snoozed if k not in snoozed)
    changed = set(previous_errors) != set(failures) or expired_pending
    state.update(checked=now, failed=list(failures), lease=0)
    state["snoozed"] = snoozed
    state["failures"] = min(4, state.get("failures", 0) + 1) if failures else 0
    state["next"] = now + (
        min(3600, INTERVAL * 2 ** (state["failures"] - 1)) if failures and not values else INTERVAL
    )
    last, pending = state["last"], state["pending"]
    corr = state.setdefault("corr", {})
    for key, current in values.items():
        old = last.get(key)
        last[key] = current
        changeset = ("value", "more", "marker", "conflict_digest")
        extra_changed = False
        if key == "orders" and "matched" in current:
            prev_corr = corr.get("orders")
            cur_corr = {"matched": current["matched"], "unknown": current.get("unknown", 0)}
            corr["orders"] = cur_corr
            if old is not None and (
                (prev_corr is None and (current.get("matches", 0) > 0 or current.get("unknown", 0) > 0))
                or (prev_corr is not None and prev_corr != cur_corr)
            ):
                extra_changed = True
        if key == "calendar" and state.get("agents"):
            if current.get("prepare") and (old is None or old.get("prepare") != current.get("prepare")):
                extra_changed = old is not None
            future = [t - 600 for t in current["starts"] if t - 600 > now]
            if future:
                state["next"] = min(state["next"], min(future))
        new_conflict = (
            key == "calendar"
            and "conflict_digest" in current
            and (old is None or "conflict_digest" not in old)
            and current.get("conflicts", 0) > 0
        )
        cleared_conflict = (
            key == "calendar"
            and old is not None
            and "conflict_digest" not in current
            and old.get("conflicts", 0) > 0
        )
        if old is None or (
            not extra_changed
            and not new_conflict
            and not cleared_conflict
            and all(old.get(k) == current.get(k) for k in changeset if k in old and k in current)
        ):
            continue
        changed = True
        item = pending.get(key, {})
        entry = dict(
            source=key,
            before=item.get("before", old["value"]),
            value=current["value"],
            more=current["more"],
            at=now,
            changes=item.get("changes", 0) + 1,
        )
        if key == "calendar" and "conflicts" in current:
            entry["conflicts"] = current["conflicts"]
        pending[key] = entry
    if changed:
        visible_pending = any(k not in snoozed for k in pending)
        state["notice"] = secrets.token_hex(10) if visible_pending or failures else None


def poll(memory, *, force=False):
    if memory.automation_paused():
        if force:
            raise WatchError("Resume automation in Inbox first.")
        return None
    rev, state = memory.app_watch()
    now = int(time.time())
    if not state.get("grants") or state.get("lease", 0) > now:
        return None
    if not force and now < state["next"]:
        return None
    accounts = _accounts()
    if _changed(state, accounts):
        if memory.save_app_watch(
            rev, _stop("Connection changed. Choose apps again to restart monitoring.")
        ):
            memory.retire_assignments(rev + 1, {})
        return "paused"
    # Reserve before network calls. A crash expires the lease. Pausing or
    # changing the setup during a request invalidates this revision.
    orig_state = json.loads(json.dumps(state))
    orig_state.pop("lease", None)
    state["lease"] = now + LEASE
    if not memory.save_app_watch(rev, state):
        return None
    from .agents import is_agent_enabled

    detailed = (
        state.get("agents") is True
        and {"orders", "stock"} <= state["grants"].keys()
        and is_agent_enabled("sales", data_dir=memory.db_path.parent)
    )
    tasks = {k: (lambda name=k: _measure(name, accounts[name], detailed)) for k in state["grants"]}
    values, failures = app_briefing.collect(tasks)
    amounts = values.get("orders",{}).pop("_amounts",{})
    match = _correlate(values)
    if match is not None:
        orders, unknown = match
        values["orders"].update(matches=len(orders), unknown=unknown, matched=_digest(orders))
    if memory.automation_paused():
        memory.save_app_watch(rev + 1, orig_state)
        return "paused"
    if _changed(state, _accounts()):
        if memory.save_app_watch(
            rev + 1, _stop("Connection changed. Choose apps again to restart monitoring.")
        ):
            memory.retire_assignments(rev + 2, {})
        return "paused"
    _apply(state, values, failures, int(time.time()))
    from .agent_runtime import review_app_changes

    state["reviews"] = review_app_changes(state, memory.db_path.parent)
    if memory.automation_paused():
        memory.save_app_watch(rev + 1, orig_state)
        return "paused"
    save_state = memory.save_app_watch(rev + 1, state, require_unpaused=True, return_status=True)
    if save_state == "paused":
        memory.save_app_watch(rev + 1, orig_state)
        return "paused"
    if save_state != "saved":
        return "superseded"
    from .agent_assignments import sync

    sync(memory, rev + 2, state)
    if detailed and match and match[0]:
        from .order_actions import apply_watch
        apply_watch(memory, accounts["orders"], match[0], amounts, rev + 2)
    return "partial" if failures and values else "failed" if failures else "checked"


def update(
    memory, action, *, revision=None, sources=None, nights=True, agents=False, prepare=False,
    source=None, minutes=None,
):
    rev, state = memory.app_watch()
    if action == "pause":
        while not memory.save_app_watch(rev, _stop()):
            rev, _ = memory.app_watch()
        memory.retire_assignments(rev + 1, {})
        return status(memory)
    if type(revision) is not int or rev != revision:
        raise WatchError("Monitoring changed. Refresh Inbox and try again.")
    if action == "enable":
        if memory.automation_paused():
            raise WatchError("Resume automation in Inbox before enabling checks.")
        if state.get("grants"):
            raise WatchError("Pause monitoring before changing the selected apps.")
        accounts = _accounts()
        if (
            not isinstance(sources, list)
            or not sources
            or any(not isinstance(key, str) or key not in accounts for key in sources)
            or type(nights) is not bool
            or type(agents) is not bool
            or type(prepare) is not bool
            or (prepare and not agents)
        ):
            raise WatchError("Choose at least one configured app and check the settings.")
        grants = {k: _digest(accounts[k]) for k in LABELS if k in sources}
        state = dict(
            grants=grants,
            nights=nights,
            agents=agents,
            next=0,
            last={},
            pending={},
            session=secrets.token_hex(16),
            prepare=prepare,
        )
    elif not state.get("grants"):
        raise WatchError("Choose apps in Inbox and enable monitoring first.")
    elif action == "check":
        if not poll(memory, force=True):
            raise WatchError("A check is already in progress.")
        return status(memory)
    elif action == "ack":
        if state.get("lease", 0) > time.time():
            raise WatchError("Wait for the check to finish before clearing alerts.")
        state.update(pending={}, reviews=[], notice=None)
    elif action == "dismiss":
        if state.get("lease", 0) > time.time():
            raise WatchError("Wait for the check to finish before clearing alerts.")
        if not isinstance(source, str) or source not in (state.get("grants") or {}):
            raise WatchError("Choose a valid monitored app alert to dismiss.")
        pending = dict(state.get("pending") or {})
        pending.pop(source, None)
        state["pending"] = pending
        from .agent_runtime import review_app_changes

        state["reviews"] = review_app_changes(state, memory.db_path.parent)
        snoozed = _active_snoozed(state, int(time.time()))
        state["snoozed"] = snoozed
        visible_pending = any(k not in snoozed for k in pending)
        state["notice"] = (state.get("notice") or secrets.token_hex(10)) if (visible_pending or state.get("failed")) else None
    elif action == "snooze":
        if state.get("lease", 0) > time.time():
            raise WatchError("Wait for the check to finish before snoozing alerts.")
        if not isinstance(source, str) or source not in (state.get("grants") or {}):
            raise WatchError("Choose a valid monitored app alert to snooze.")
        if type(minutes) is not int or not 5 <= minutes <= 1440:
            raise WatchError("Choose a snooze duration between 5 and 1440 minutes.")
        now = int(time.time())
        snoozed = _active_snoozed(state, now)
        snoozed[source] = now + minutes * 60
        state["snoozed"] = snoozed
        visible_pending = any(k not in snoozed for k in (state.get("pending") or {}))
        state["notice"] = state.get("notice") if (visible_pending or state.get("failed")) else None
    elif action == "unsnooze":
        if state.get("lease", 0) > time.time():
            raise WatchError("Wait for the check to finish before updating snoozed alerts.")
        if not isinstance(source, str) or source not in (state.get("grants") or {}):
            raise WatchError("Choose a valid monitored app alert to unsnooze.")
        now = int(time.time())
        snoozed = _active_snoozed(state, now)
        snoozed.pop(source, None)
        state["snoozed"] = snoozed
        if source in (state.get("pending") or {}):
            state["notice"] = state.get("notice") or secrets.token_hex(10)
    else:
        raise WatchError("Unknown monitoring action.")
    if not memory.save_app_watch(rev, state):
        raise WatchError("Another check finished. Refresh Inbox before continuing.")
    if action == "enable":
        poll(memory, force=True)
    elif action == "ack":
        memory.retire_assignments(rev + 1, {})
    elif action == "dismiss":
        from .agent_assignments import sync

        sync(memory, rev + 1, state)
    return status(memory)


def _change_line(item):
    key = item["source"]
    subject = {
        "mail": "Your unread email count",
        "calendar": "The number of meetings in the next half hour",
        "tasks": "The number of tasks due or overdue",
        "orders": "The number of orders being processed",
        "stock": "The number of products out of stock",
        "customers": "The number of possible customer emails",
        "instagram": "The comment count on recent Instagram posts",
    }[key]
    before, value = item["before"], item["value"]
    overlap = (
        f" ({item['conflicts']} overlapping)"
        if key == "calendar" and item.get("conflicts", 0) > 0
        else ""
    )
    if before == value:
        return f"{LABELS[key]} changed. The count is still {value}.{overlap}"
    limit = " in the sample" if item["more"] else ""
    return f"{subject} went from {before} to {value}{limit}.{overlap}"


def conversation(memory, command):
    from .agent_assignments import conversation as assignment
    from .app_conversation import normalize
    from .mail_conversation import result

    line = normalize(command).casefold()
    if line in ("pause all automation","pause automation","pause scheduled work"):
        memory.pause_automation(True)
        return result("Scheduled work and approvals paused. Existing calls may finish. Resume in Inbox.",operation="apps.pause")
    if line in ("resume all automation","resume automation","resume scheduled work"):
        return result("Resume automation in Inbox on this computer.", "clarify", operation="apps.pause")
    if line in ("enable app monitoring", "turn on app alerts", "start app monitoring"):
        return result(
            "Choose which apps to check under Inbox, then turn on monitoring there.",
            "clarify",
            operation="apps.watch",
        )
    if line in ("pause app monitoring", "stop app monitoring", "turn off app alerts"):
        update(memory, "pause")
        return result(
            "App monitoring is off. Separate Gmail alerts are unchanged.", operation="apps.watch"
        )
    if line not in (
        "show app alerts",
        "show my app alerts",
        "app monitoring status",
        "check monitored apps",
        "check my monitored apps",
        "show agent reviews",
    ):
        return assignment(memory, command)
    data = status(memory)
    if not data["enabled"]:
        return result(
            data["issue"] or "Monitoring is off. Choose apps in Inbox.",
            "clarify",
            operation="apps.watch",
        )
    if line.startswith("check "):
        try:
            data = update(memory, "check", revision=data["revision"])
        except WatchError as error:
            return result(str(error), "clarify", operation="apps.watch")
    if data["issue"]:
        return result(data["issue"], "failed", operation="apps.watch")
    pending = {
        item["source"]: ("Last known update. " if item["source"] in data["failed"] else "")
        + _change_line(item)
        for item in data["pending"]
    }
    n = len(pending)
    summary = "You have one update." if n == 1 else f"You have {n} updates."
    if not n:
        summary = "No pending changes from completed checks."
    warning = ""
    if data["failed"]:
        warning = "I couldn't check " + ", ".join(LABELS[k] for k in data["failed"]) + "."
    if data["busy"] or not data["checked"]:
        note = "Automation is paused." if data["paused"] and not data["checked"] else "A check is pending."
        warning = (warning + " " + note).strip()
    outcome = (
        "failed"
        if data["selected"] and len(data["failed"]) == len(data["selected"])
        else "partial" if data["failed"] or not data["checked"] else "done"
    )
    reviews = [f"{r['agent'].title()} · {r['title']}. {r['action']}" for r in data["reviews"]]
    if line == "show agent reviews" and not data["agents"]:
        return result(
            "Local specialist reviews are off. Choose them in Inbox.", "clarify", operation="apps.watch"
        )
    focus = data["reviews"][0]["source"] if reviews else None
    snoozed_keys = set(data.get("snoozed") or {})
    unsnoozed = {k: v for k, v in pending.items() if k not in snoozed_keys}
    n_visible = len(unsnoozed)
    lead = unsnoozed.get(focus) or next(iter(unsnoozed.values()), "")
    if line == "show agent reviews":
        spoken = reviews[0] if reviews else "There are no open specialist reviews."
    elif lead:
        spoken = lead + (f" You have {n_visible - 1} more in Inbox." if n_visible > 1 else "")
    elif n > 0 and n_visible == 0:
        spoken = "" if warning else "All pending updates are snoozed."
    else:
        spoken = "" if warning else summary
    spoken = " ".join(filter(None, [warning, spoken]))
    return result(
        "\n".join(filter(None, [summary, warning, *pending.values(), *reviews])),
        outcome,
        operation="apps.watch",
        spoken=spoken,
        count=n,
    )
