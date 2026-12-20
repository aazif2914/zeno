"""1-click ready-to-run workflow recipes for instant real-world value."""
from __future__ import annotations

from .doctor import format_doctor, run_doctor
from .utilities import news_headlines

RECIPES: tuple[dict, ...] = (
    {
        "id": "morning-digest",
        "title": "Morning Digest",
        "mode": "default",
        "description": "Quick daily health check, reminders summary, and top world headlines.",
    },
    {
        "id": "founder-weekly",
        "title": "Founder Weekly Review",
        "mode": "business",
        "description": "Pulls business suite status, Second Brain business playbooks, and key next actions.",
    },
    {
        "id": "trader-prep",
        "title": "Trader Pre-Market Prep",
        "mode": "trader",
        "description": "Surfaces risk checklists, trade journal posture, and top business/market news.",
    },
    {
        "id": "school-admin-check",
        "title": "School Admin Check",
        "mode": "school",
        "description": "Summarizes admin/academic policies, active mode briefing, and system readiness.",
    },
    {
        "id": "exam-sprint",
        "title": "Exam Prep Sprint",
        "mode": "student",
        "description": "Shows study recall guidance, due review readiness, and distraction-free focus checklist.",
    },
)


def list_recipes() -> list[dict]:
    return [dict(r) for r in RECIPES]


def run_recipe(recipe_id: str, brain=None) -> dict:
    rid = (recipe_id or "").strip().lower()
    recipe = next((r for r in RECIPES if r["id"] == rid), None)
    if recipe is None:
        available = ", ".join(r["id"] for r in RECIPES)
        return {"ok": False, "detail": f"Unknown recipe '{rid}'. Available: {available}"}

    sections: list[str] = [f"# {recipe['title']}"]

    if rid == "morning-digest":
        sections.append(format_doctor(run_doctor(brain)))
        news = news_headlines("world", limit=5)
        if news.get("ok") and news.get("items"):
            sections.append("## Top Headlines\n" + "\n".join(f"- {i['title']}" for i in news["items"]))
        else:
            sections.append("## Top Headlines\nOffline or feed unreachable — check internet connection.")
    elif rid == "founder-weekly":
        if brain is not None and getattr(brain, "second_brain", None) is not None:
            hits = brain.second_brain.recall("weekly business review kpi margin", domain="business", limit=3)
            if hits:
                sections.append("## Business Playbooks\n" + "\n".join(f"- {h['title']}: {h['content'][:180]}" for h in hits))
        if brain is not None and getattr(brain, "suite", None) is not None:
            try:
                sections.append("## Workspace Overview\n" + str(brain.suite.format_overview() if hasattr(brain.suite, "format_overview") else brain.suite.overview()))
            except Exception as exc:
                sections.append(f"## Workspace Overview\nCould not read suite overview: {exc}")
        sections.append("## Next Focus\nPick 1 bottleneck to solve and 1 repeatable task to automate with approval gates.")
    elif rid == "trader-prep":
        if brain is not None and getattr(brain, "second_brain", None) is not None:
            hits = brain.second_brain.recall("risk management stop loss position sizing", domain="trading", limit=3)
            if hits:
                sections.append("## Trading Risk Rules\n" + "\n".join(f"- {h['title']}: {h['content'][:220]}" for h in hits))
        news = news_headlines("markets business", limit=4)
        if news.get("ok") and news.get("items"):
            sections.append("## Market News\n" + "\n".join(f"- {i['title']}" for i in news["items"]))
        sections.append("## Safety Reminder\nPaper-test new ideas first; real broker orders stay approval-gated.")
    elif rid == "school-admin-check":
        if brain is not None and getattr(brain, "second_brain", None) is not None:
            hits = brain.second_brain.recall("circular notice lesson plan school", limit=3)
            if hits:
                sections.append("## School Templates\n" + "\n".join(f"- [{h['domain']}] {h['title']}" for h in hits))
        sections.append(format_doctor(run_doctor(brain)))
    elif rid == "exam-sprint":
        if brain is not None and getattr(brain, "second_brain", None) is not None:
            hits = brain.second_brain.recall("active recall flashcards exam revision", domain="study", limit=2)
            if hits:
                sections.append("## Revision Playbook\n" + "\n".join(f"- {h['title']}: {h['content'][:260]}" for h in hits))
        sections.append("## 45-Minute Sprint Plan\n1. 5 min recall dump\n2. 25 min weak-topic drill\n3. 10 min flashcards\n4. 5 min break")

    return {"ok": True, "id": rid, "title": recipe["title"], "report": "\n\n".join(sections)}
