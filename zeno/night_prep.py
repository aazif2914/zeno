"""Lightweight overnight prep pack (local, zero background bloat).

Triggered by ``good night`` / ``night prep``. Gathers tomorrow's readiness
snapshot from existing local ZenO data (briefing, pending approvals, due CRM
follow-ups, optional news headlines) into ``data/briefings/morning-<date>.md``
so everything is ready for morning review — nothing is ever auto-sent.
"""
from __future__ import annotations

import datetime
from pathlib import Path
from typing import Callable


def build_night_prep(
    *,
    out_dir: Path | None = None,
    memory=None,
    suite=None,
    briefing_fn: Callable | None = None,
    news_fn: Callable | None = None,
    include_news: bool = True,
) -> dict:
    """Compile and save a ready-to-review morning approval pack."""
    tomorrow = datetime.date.today() + datetime.timedelta(days=1)
    sections: list[str] = [f"# Morning Approval Pack — {tomorrow.strftime('%A, %d %B %Y')}"]
    try:
        from .agents import load_agents_state
        from .brand_profile import load_brand_profile

        bp = load_brand_profile()
        paused = load_agents_state().get("disabled") or []
        meta = []
        if bp.get("org_name"):
            meta.append(f"Workspace: {bp['org_name']}")
        if bp.get("working_hours"):
            meta.append(f"Hours: {bp['working_hours']}")
        if paused:
            meta.append(f"Paused agents: {', '.join(paused)}")
        if meta:
            sections.append(" · ".join(meta))
    except Exception:
        pass

    # 1. Existing daily briefing
    unavailable: list[str] = []
    brief_text = ""
    if briefing_fn is not None:
        try:
            brief_text = str(briefing_fn() or "").strip()
        except Exception:
            brief_text = ""
            unavailable.append("briefing")
    elif memory is not None:
        try:
            from .brief import build_briefing

            brief_text = str(build_briefing(memory) or "").strip()
        except Exception:
            brief_text = ""
            unavailable.append("briefing")
    if brief_text:
        sections.append("## Daily Briefing\n" + brief_text)

    # 2. Pending approvals waiting for review
    pending_lines: list[str] = []
    approvals_failed = False
    if memory is not None and hasattr(memory, "pending_actions"):
        try:
            for item in memory.pending_actions()[:10]:
                label = item.get("summary") or item.get("kind") or "Pending action"
                aid = item.get("id")
                pending_lines.append(f"- [{aid}] {label}" if aid is not None else f"- {label}")
        except Exception:
            approvals_failed = True
            unavailable.append("approvals")
    if pending_lines:
        sections.append("## Pending Approvals (Review First)\n" + "\n".join(pending_lines))
    elif approvals_failed:
        sections.append("## Pending Approvals\n- Unavailable — could not read pending approvals.")
    else:
        sections.append("## Pending Approvals\n- Nothing waiting for approval.")

    # 3. Due CRM follow-ups
    due_lines: list[str] = []
    if suite is not None and hasattr(suite, "deal_due"):
        try:
            for d in suite.deal_due(tomorrow.isoformat())[:10]:
                who = d.get("client") or d.get("company") or d.get("name") or "Lead"
                stage = d.get("stage") or "open"
                due_lines.append(f"- {who} ({stage})")
        except Exception:
            unavailable.append("crm")
    if due_lines:
        sections.append("## Due Follow-Ups\n" + "\n".join(due_lines))

    # 4. Optional lightweight headlines snapshot
    news_lines: list[str] = []
    if include_news:
        try:
            fetcher = news_fn
            if fetcher is None:
                from .utilities import news_headlines

                fetcher = lambda: news_headlines("world", limit=5)  # noqa: E731
            res = fetcher() or {}
            if res.get("ok"):
                for item in (res.get("items") or [])[:5]:
                    title = str(item.get("title") or "").strip()
                    if title:
                        news_lines.append(f"- {title}")
        except Exception:
            unavailable.append("news")
    if news_lines:
        sections.append("## Headlines to Watch\n" + "\n".join(news_lines))

    if unavailable:
        sections.append("## Unavailable Checks\n- Could not verify: " + ", ".join(unavailable) + ".")
    sections.append(
        "---\nNothing was sent, posted, or modified automatically. "
        "Review and approve anything you want executed."
    )
    markdown = "\n\n".join(sections)

    saved_path = ""
    if out_dir is not None:
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / f"morning-{tomorrow.isoformat()}.md"
        path.write_text(markdown + "\n", encoding="utf-8")
        saved_path = str(path)

    summary_bits: list[str] = []
    if pending_lines:
        summary_bits.append(f"{len(pending_lines)} approval{'s' if len(pending_lines) != 1 else ''}")
    if due_lines:
        summary_bits.append(f"{len(due_lines)} follow-up{'s' if len(due_lines) != 1 else ''}")
    if summary_bits:
        body_note = " and ".join(summary_bits) + " waiting."
        if unavailable:
            body_note += f" Unavailable (not checked): {', '.join(unavailable)}."
    elif unavailable:
        body_note = f"Some checks were unavailable ({', '.join(unavailable)}). Review before acting."
    else:
        body_note = "No pending approvals or due follow-ups — clean slate."
    spoken = (
        f"Tomorrow's pack for {tomorrow.strftime('%A')} is saved. "
        + body_note
        + " Nothing was sent automatically."
    )
    if saved_path:
        spoken += f" Full pack saved as {Path(saved_path).name}."

    return {
        "ok": True,
        "status": "partial" if unavailable else "done",
        "unavailable": unavailable,
        "date": tomorrow.isoformat(),
        "pending_count": len(pending_lines),
        "due_count": len(due_lines),
        "news_count": len(news_lines),
        "path": saved_path,
        "markdown": markdown,
        "text": spoken,
    }
