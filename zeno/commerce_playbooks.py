"""Curated Ecommerce, Management & Multi-Platform Growth playbooks.

Seeds concise, searchable notes into ZenO's Second Brain (FTS5) on demand —
zero prompt bloat when you aren't asking about those topics.
"""
from __future__ import annotations

PLAYBOOKS: tuple[dict[str, str], ...] = (
    {
        "domain": "ecommerce",
        "kind": "playbook",
        "title": "Unit Economics & Margin Gate",
        "content": (
            "Before scaling paid traffic: calculate contribution margin = price - COGS - shipping "
            "- payment fees - expected returns. Target >= 3x markup or >= 55% gross margin. "
            "Break-even ROAS = price / contribution margin. Never scale a product with negative pre-ad margin."
        ),
    },
    {
        "domain": "ecommerce",
        "kind": "playbook",
        "title": "Discount Impact & Bundle Ladder",
        "content": (
            "Cutting price by 20% on a 40% margin product requires 2x the unit volume just to earn the same profit. "
            "Prefer value-add bundles, free-shipping thresholds above current AOV, and post-purchase upsells over flat discounts."
        ),
    },
    {
        "domain": "business",
        "kind": "playbook",
        "title": "ABC Inventory & Cash Conversion Cycle",
        "content": (
            "Protect stock on A-tier SKUs (top 80% revenue), monitor B-tier weekly, and liquidate/bundle C-tier dead stock. "
            "Track Cash Conversion Cycle = DIO + DSO - DPO. Keep reorder quantity = daily_sales * (lead_time + safety_days) - current_stock."
        ),
    },
    {
        "domain": "business",
        "kind": "playbook",
        "title": "Founder Weekly 5-Number Scorecard & Delegation",
        "content": (
            "Review 5 numbers every week: Cash Collected, Contribution Margin %, MER (Revenue / Ad Spend), "
            "Overdue Invoices, and Days of Cover on A-SKUs. Delegate only reversible tasks with one clear owner, deadline, and metric."
        ),
    },
    {
        "domain": "marketing",
        "kind": "playbook",
        "title": "Instagram Reels & Carousel Hook Rules",
        "content": (
            "Win the first 1.5 seconds with a visual change + specific problem statement. "
            "Carousels follow: Problem -> Costly Mistake -> Simple Framework -> Proof -> Save/Comment CTA. "
            "Pair keyword-comment CTAs with fast manual or approved DM follow-up."
        ),
    },
    {
        "domain": "marketing",
        "kind": "playbook",
        "title": "X (Twitter) Threads & Creative Testing Matrix",
        "content": (
            "Keep single posts under 240 chars with one sharp lesson, contrarian take, or real number. "
            "Test paid creatives systematically: 3 hooks x 2 angles x 1 offer before touching targeting. "
            "Kill underperforming ads quickly; scale winners only when MER and break-even ROAS hold."
        ),
    },
    {
        "domain": "marketing",
        "kind": "playbook",
        "title": "Email Retention Core Flows",
        "content": (
            "Highest-ROI owned channel flows: (1) Abandoned checkout 3-email sequence, "
            "(2) Post-purchase thank-you + usage guide + upsell, (3) 30/60-day win-back, "
            "and (4) Clear invoice payment chase at due today, 7d overdue, and 14d overdue."
        ),
    },
)


def seed_playbooks(second_brain) -> dict:
    """Idempotently add curated playbooks into Second Brain (FTS5)."""
    if second_brain is None:
        return {"ok": False, "added": 0, "skipped": 0, "text": "Second Brain is unavailable."}

    existing_titles: set[str] = set()
    try:
        if hasattr(second_brain, "list_entries"):
            rows = second_brain.list_entries(limit=500)
        elif hasattr(second_brain, "list_notes"):
            rows = second_brain.list_notes(limit=500)
        else:
            rows = []
        for r in rows:
            existing_titles.add(str(r.get("title") or "").strip().lower())
    except Exception:
        pass

    added = 0
    skipped = 0
    for pb in PLAYBOOKS:
        if pb["title"].strip().lower() in existing_titles:
            skipped += 1
            continue
        if hasattr(second_brain, "save"):
            second_brain.save(pb["domain"], pb["title"], pb["content"], kind=pb["kind"], source="playbooks")
            added += 1
        elif hasattr(second_brain, "add_note"):
            try:
                second_brain.add_note(pb["domain"], pb["title"], pb["content"], kind=pb["kind"])
            except TypeError:
                second_brain.add_note(pb["domain"], pb["title"], pb["content"])
            added += 1
        elif hasattr(second_brain, "add"):
            second_brain.add(pb["domain"], pb["title"], pb["content"], kind=pb["kind"])
            added += 1
        else:
            return {"ok": False, "added": 0, "skipped": skipped, "text": "Second Brain does not expose save()."}

    return {
        "ok": True,
        "added": added,
        "skipped": skipped,
        "total": len(PLAYBOOKS),
        "text": f"Seeded {added} playbook(s) into Second Brain ({skipped} already present).",
    }
