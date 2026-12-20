"""Weekly 'Time Machine' local analytics: zero-cloud pattern detection."""
from __future__ import annotations

import time
from datetime import date, datetime


def analyze_patterns(suite, *, now: float | None = None, today: str | None = None) -> dict:
    """Scan CRM deals, trade journal, flashcards, and decisions locally for patterns."""
    ts = time.time() if now is None else float(now)
    day_str = today or date.today().isoformat()
    insights: list[dict] = []

    # 1. Trading time-of-day & strategy patterns
    trades = suite.journal_list(limit=200)
    closed = [t for t in trades if t.get("status") == "closed" and t.get("pnl") is not None]
    if len(closed) >= 2:
        morning = [t for t in closed if datetime.fromtimestamp(float(t.get("created_at") or ts)).hour < 12]
        later = [t for t in closed if datetime.fromtimestamp(float(t.get("created_at") or ts)).hour >= 12]
        def _wr(rows):
            return round(100.0 * sum(1 for x in rows if float(x["pnl"]) > 0) / len(rows), 1) if rows else None
        m_wr, l_wr = _wr(morning), _wr(later)
        if m_wr is not None and l_wr is not None and abs(m_wr - l_wr) >= 15:
            better = "before noon" if m_wr > l_wr else "afternoon/evening"
            insights.append({
                "area": "trading",
                "title": f"Stronger win rate {better}",
                "detail": f"Morning win rate: {m_wr}% ({len(morning)} trades) vs later: {l_wr}% ({len(later)} trades).",
            })
        by_strat: dict[str, list[float]] = {}
        for t in closed:
            key = str(t.get("strategy") or "Untagged").strip() or "Untagged"
            by_strat.setdefault(key, []).append(float(t["pnl"]))
        best_s = max(by_strat.items(), key=lambda kv: sum(kv[1]))
        insights.append({
            "area": "trading",
            "title": f"Top strategy by PnL: {best_s[0]}",
            "detail": f"Net {round(sum(best_s[1]), 2)} across {len(best_s[1])} closed trade(s).",
        })

    # 2. CRM stale deals & overdue follow-ups
    deals = suite.deal_list(limit=200)
    stale = [
        d for d in deals
        if d.get("stage") not in ("won", "lost")
        and (ts - float(d.get("updated_at") or ts)) > 5 * 86400
    ]
    due = suite.deal_due(today=day_str)
    if stale:
        insights.append({
            "area": "business",
            "title": f"{len(stale)} deal(s) untouched for 5+ days",
            "detail": "Top stale: " + ", ".join(str(d["name"]) for d in stale[:3]) + ".",
        })
    if due:
        insights.append({
            "area": "business",
            "title": f"{len(due)} follow-up(s) due or overdue",
            "detail": "Check: " + ", ".join(f"{d['name']} ({d['due_date']})" for d in due[:3]) + ".",
        })

    # 3. Student weak-spot flashcards (Box 1 with repeats)
    cards_due = suite.card_due(limit=50, now=ts)
    sticky = [c for c in cards_due if int(c.get("box") or 1) == 1 and int(c.get("reviews") or 0) >= 1]
    if sticky:
        subjects: dict[str, int] = {}
        for c in sticky:
            subj = str(c.get("subject") or "General")
            subjects[subj] = subjects.get(subj, 0) + 1
        top_subj, cnt = max(subjects.items(), key=lambda kv: kv[1])
        insights.append({
            "area": "student",
            "title": f"Focus revision on {top_subj}",
            "detail": f"{cnt} card(s) keep resetting to Box 1 — drill these first.",
        })
    elif cards_due:
        insights.append({
            "area": "student",
            "title": f"{len(cards_due)} flashcard(s) ready for review",
            "detail": "Quick daily active recall prevents cramming.",
        })

    # 4. Decisions awaiting outcome review
    if hasattr(suite, "decision_due"):
        rev = suite.decision_due(today=day_str)
        if rev:
            insights.append({
                "area": "decisions",
                "title": f"{len(rev)} decision(s) due for outcome review",
                "detail": "Review: " + ", ".join(str(r["title"]) for r in rev[:3]) + ".",
            })

    return {
        "ok": True,
        "generated_at": ts,
        "count": len(insights),
        "insights": insights,
        "summary": (
            "No patterns detected yet — log a few deals, trades, decisions, or flashcards first."
            if not insights
            else "\n".join(f"• [{i['area'].title()}] {i['title']}: {i['detail']}" for i in insights)
        ),
    }
