"""Local order holds and reply drafts. No store or messaging writes."""

import hashlib

from . import auto_policy


def reference(account, order_id):
    site = str((account or {}).get("site_url") or "").strip().rstrip("/")
    if not site or type(order_id) is not int or order_id <= 0:
        return ""
    stamp = hashlib.sha256(site.encode()).hexdigest()[:12]
    return f"Order #{order_id} · {stamp}"


def apply_watch(memory, account, matches, amounts, revision):
    """The policy receipt itself is the local hold or draft. Undo deactivates it."""
    with memory._lock:
        if memory.app_watch()[0] != revision:
            return
        policy = auto_policy.get_policy(memory)
        if not policy["enabled"] or policy["paused"]:
            return
        # Reserve scarce capacity for holds first. Never infer an amount or currency.
        for action, body in (
            (
                "hold_out_of_stock_order",
                "Completion blocked in Zeno. Check stock and undo here to release.",
            ),
            (
                "draft_tracking_reply",
                "Thanks for your order. We're checking availability and will share tracking when dispatch is confirmed.",
            ),
        ):
            if action not in policy["actions"]:
                continue
            for oid in matches:
                ref = reference(account, oid)
                total, currency = amounts.get(oid, (None, None))
                if (
                    not ref
                    or not isinstance(total, str)
                    or not isinstance(currency, str)
                ):
                    continue
                result = auto_policy.evaluate(
                    memory,
                    action,
                    order_value=total,
                    currency=currency,
                    reference=ref,
                    summary=body,
                    idempotency_key=f"watch:{action}:{ref}",
                    watch_revision=revision,
                )
                if result["reason"] in (
                    "daily_cap_reached",
                    "automation_paused",
                    "watch_changed",
                    "policy_disabled",
                ):
                    return


def held(memory, order_id):
    from .ecommerce import _store_cfg

    with memory._lock:
        if not auto_policy._table_exists(memory.conn, "auto_policy_log"):
            return False
        ref = reference(_store_cfg(), order_id)
        return bool(
            ref
            and memory.conn.execute(
                "SELECT 1 FROM auto_policy_log WHERE reference=? AND status='applied' "
                "AND action='hold_out_of_stock_order' LIMIT 1",
                (ref,),
            ).fetchone()
        )


def show(memory):
    from .actions import ActionResult

    with memory._lock:
        if not auto_policy._table_exists(memory.conn, "auto_policy_log"):
            rows = []
        else:
            rows = memory.conn.execute(
                "SELECT reference,summary FROM auto_policy_log WHERE status='applied' "
                "AND reference LIKE 'Order #%' ORDER BY id DESC LIMIT 20"
            ).fetchall()
    result = ActionResult(
        (
            "\n".join(f"{ref} · {body}" for ref, body in rows)
            if rows
            else "No active local holds or tracking drafts. Enable Orders, Stock and local reviews in Inbox, then set Auto-approve limits in Extensions."
        ),
        "done",
    )
    result.private_result = True
    result.spoken = (
        f"I found {len(rows)} recent local order actions." if rows else str(result)
    )
    return result
