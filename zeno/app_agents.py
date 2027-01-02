"""Specialist Inbox reviews. No network access, generative model, or write capability."""

from __future__ import annotations

from .app_watch import LABELS, COMMANDS

# This allow-list is deliberately separate from the model's tool menu.
SCOPES = {
    "operator": ("calendar", "tasks", "mail"),
    "sales": ("orders", "stock", "customers"),
    "marketer": ("instagram",),
    "guardian": ("health",),
}


def review(agent_id, pending, counts, failed):
    """One open task per specialist. Do not treat a failed read as a zero count."""
    scope = SCOPES[agent_id]
    if agent_id == "guardian":
        if not failed:
            return None
        return dict(
            agent=agent_id,
            priority=0,
            title="Restore interrupted checks",
            action="Test access in Apps. Avoid acting on older figures.",
            evidence=[LABELS[key] + " unavailable" for key in failed],
            tools_used=["monitor.health"],
            command="",
            source="health",
        )

    fresh = {k: counts[k] for k in scope if k in counts and k not in failed}
    changes = [k for k in fresh if k in pending]
    if not changes:
        return None
    evidence = []
    for key, metric in fresh.items():
        value = metric["value"]
        change = pending.get(key)
        line = f"{LABELS[key]} · {value}"
        if change:
            before = change["before"]
            line += f" (was {before})" if before != value else " (view changed)"
        if metric.get("more"):
            line += " · limited sample"
        if key == "customers" and metric.get("unknown"):
            line += f" · {metric['unknown']} unusable addresses"
        evidence.append(line)

    active = {k for k, item in fresh.items() if item["value"] > 0}
    focus = changes[0]
    priority = 3
    if agent_id == "operator":
        if "calendar" in active:
            focus, priority = "calendar", 1
            title = "Prepare for the next meeting"
            from datetime import datetime
            next_start = fresh["calendar"]["starts"][0]
            starts_at = datetime.fromtimestamp(next_start).strftime("%H:%M")
            when = "now" if fresh["calendar"]["prepare"] else "at " + datetime.fromtimestamp(next_start-600).strftime("%H:%M")
            action = f"Start preparing {when} for the {starts_at} meeting."
            conflicts = int(fresh["calendar"].get("conflicts") or 0)
            if conflicts > 0:
                evidence.append(f"{conflicts} overlapping timed meeting pair(s)")
                action += f" Resolve {conflicts} overlapping meeting conflict(s)."
            if "tasks" in active:
                action += " Decide which due tasks must be handled before the meeting."
            if "mail" in active:
                action += " Separate time-sensitive mail from replies that can wait."
        elif "tasks" in active:
            focus, priority = "tasks", 2
            title, action = "Review due tasks", "Pick the first deadline to handle."
        elif "mail" in active:
            focus = "mail"
            title, action = (
                "Review unread messages",
                "Check senders and subjects before deciding which need a reply.",
            )
        else:
            title, action = (
                "Schedule or inbox changed",
                "Check the latest list before closing this update.",
            )
    elif agent_id == "sales":
        if "customers" in active:
            focus, priority = "customers", 1
            title = "Review possible customer follow-ups"
            action = "Verify the sender and which order the message concerns before responding."
            if "stock" in active and fresh.get("orders", {}).get("matches"):
                priority = 0
                action += (
                    " Stock conflicts also need separate review. No link to the email is confirmed."
                )
        elif {"orders", "stock"} <= active:
            focus, priority = "orders", 1
            title = "Check fulfillment against stock"
            metric = fresh["orders"]
            if "matches" in metric:
                evidence.append(
                    f"{metric['matches']} order matches by product ID · {metric['unknown']} orders missing item data"
                )
            if metric.get("matches"):
                title, priority = "Verify stock before shipment", 0
                action = "Confirm stock allocation for the matched orders before promising shipment."
            else:
                action = (
                    "No item match confirmed in this sample. Check inventory before promising shipment."
                )
        elif "orders" in active:
            focus, priority = "orders", 2
            title, action = (
                "Review the shipping queue",
                "Verify payment and fulfillment for each processing order.",
            )
        elif "stock" in active:
            focus, priority = "stock", 2
            title, action = "Review stock gaps", "Check the affected products before reordering."
        else:
            title, action = "Store queue changed", "Check WooCommerce before closing this update."
    else:
        title, action = (
            "Review Instagram engagement",
            "Check which recent posts need a response. No replies were sent.",
        )

    command = (
        "Check fulfillment risks"
        if agent_id == "sales" and focus != "customers" and {"orders", "stock"} <= active
        else COMMANDS[focus]
    )
    if focus=="calendar":
        command="Prepare my next meeting"
    return dict(
        agent=agent_id,
        priority=priority,
        title=title,
        action=action,
        source=focus,
        evidence=evidence,
        tools_used=["monitor." + k for k in fresh],
        command=command,
    )
