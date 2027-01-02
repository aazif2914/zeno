"""Morning briefing: store pulse + memory + watchers + approvals, grounded."""
from __future__ import annotations

import time


def build_briefing(memory, store_fn=None) -> str:
    """Return a crisp, human executive briefing — only reporting real non-empty facts."""
    moment = time.strftime("%A, %H:%M")
    parts: list[str] = []

    # Store (only report when connected and has data or explicitly passed)
    try:
        fn = store_fn
        if fn is None:
            from .ecommerce import store_status as fn  # deferred
        st = fn()
        open_o = int(st.get("open_orders") or 0)
        low_s = int(st.get("low_stock") or 0)
        if open_o or low_s:
            parts.append(f"Store: {open_o} open order{'s' if open_o != 1 else ''}, {low_s} low-stock item{'s' if low_s != 1 else ''}.")
            for o in (st.get("orders") or [])[:3]:
                parts.append(f"Order #{o.get('id')} for {o.get('total')} {o.get('currency')}.")
    except Exception:
        parts.append("Store status unavailable — check WooCommerce in Apps.")

    # Approvals (most important!)
    pending = memory.pending_approvals() if memory is not None else []
    if pending:
        n = len(pending)
        first = pending[0].get("detail", "")[:100]
        parts.append(f"{n} approval{'s' if n != 1 else ''} waiting — starting with #{pending[0]['id']}: {first}.")

    # Memory & watchers (only mention when non-zero)
    if memory is not None:
        fc = int(memory.fact_count() or 0)
        kc = int(memory.knowledge_count() or 0)
        if fc or kc:
            parts.append(f"Memory holds {fc} saved fact{'s' if fc != 1 else ''} and {kc} learned item{'s' if kc != 1 else ''}.")
        watchers = memory.list_watchers()
        if watchers:
            approved = sum(1 for w in watchers if w["approved"])
            parts.append(f"{len(watchers)} watcher{'s' if len(watchers) != 1 else ''} active ({approved} approved).")

    if not parts:
        return f"It's {moment}. Quiet desk right now — no pending approvals, no store alerts, and nothing urgent chasing you. Great window for deep work if you want to knock out your top priority."
    return f"Briefing for {moment}. " + " ".join(parts)
