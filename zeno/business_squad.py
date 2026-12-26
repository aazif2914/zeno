"""One-command Business Squad planner (single-pass, zero extra deps).

Spins up four specialist lenses — Market Researcher, Sales Strategist,
Content Marketer, and Ops Lead — in ONE compact model call grounded in
Second Brain sources when available, and saves the Markdown plan locally
under ``data/squads/``.
"""
from __future__ import annotations

import datetime
import re
from pathlib import Path

from .council import _sources, sources_block
from .providers.router import call_brain

ROLES = (
    ("Market Researcher", "target buyer, positioning, competitors, demand signals"),
    ("Sales Strategist", "offer, pricing hypothesis, first 10 outreach moves"),
    ("Content Marketer", "channels, 3 concrete content angles, weekly cadence"),
    ("Ops Lead", "fulfillment checklist, key metrics, first 7-day milestones"),
)


def _slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (text or "business").lower()).strip("-")
    return (s or "business")[:40]


def _prompt(idea: str, src_text: str) -> str:
    roles_block = "\n".join(f"{i}. {name} ({focus}): 2-3 crisp, concrete bullets."
                            for i, (name, focus) in enumerate(ROLES, 1))
    return (
        f"BUSINESS IDEA: {idea}\n\n"
        + (f"SAVED KNOWLEDGE (cite [S#] when relevant):\n{src_text}\n\n" if src_text else "")
        + "Deliver a practical, no-fluff launch plan with exactly these sections:\n"
        + roles_block
        + "\n5. Day-1 Action: One concrete step to execute today.\n"
        "Never invent private stats or promise guaranteed revenue."
    )


def _offline_plan(idea: str) -> str:
    return (
        f"Business Squad Plan (local template — connect a model for custom analysis): {idea}\n\n"
        "1. Market Researcher\n"
        "- Define one specific buyer persona and the single painful problem you solve.\n"
        "- Check 3 existing alternatives and list one gap you can beat clearly.\n\n"
        "2. Sales Strategist\n"
        "- Draft a simple starter offer with clear scope and price.\n"
        "- Message 10 target buyers directly before building anything complex.\n\n"
        "3. Content Marketer\n"
        "- Pick 1 primary channel and post 3x/week: problem breakdown, proof/demo, behind-the-scenes.\n"
        "- End each post with one clear next step (reply, DM, or booking link).\n\n"
        "4. Ops Lead\n"
        "- Track leads, quotes, invoices, and delivery status in ZenO Business mode.\n"
        "- Set one weekly review metric: qualified conversations and cash collected.\n\n"
        "5. Day-1 Action\n"
        "- Write your one-sentence offer and share it with 3 people who match your target buyer."
    )


def run_business_squad(
    idea: str,
    *,
    out_dir: Path | None = None,
    second_brain=None,
    answer_fn=None,
) -> dict:
    """Generate and optionally save a 4-role Business Squad launch plan."""
    topic = (idea or "").strip()
    if not topic:
        return {
            "ok": False,
            "detail": "Give me a business idea, e.g. `launch squad AI study planner for schools`.",
            "text": "Usage: `launch squad <business idea>`",
        }

    sources = _sources(second_brain, topic, ("business", "ecommerce", "marketing"))
    src_text = sources_block(sources)
    bp_line = ""
    try:
        from .brand_profile import load_brand_profile

        bp = load_brand_profile()
        bits = [
            f"Organization: {bp['org_name']}" if bp.get("org_name") else "",
            f"Audience: {bp['audience']}" if bp.get("audience") else "",
            f"Offer: {bp['offer']}" if bp.get("offer") else "",
            f"Currency: {bp['currency']}" if bp.get("currency") else "",
        ]
        bp_line = " | ".join(b for b in bits if b)
    except Exception:
        bp_line = ""
    fn = answer_fn or call_brain
    system = (
        "You are Zeno running a four-role Business Squad launch review. "
        "Be sharp, concrete, practical, and grounded strictly in provided sources "
        "for personal facts."
    )

    offline = False
    prompt_body = _prompt(topic, src_text)
    if bp_line:
        prompt_body = f"BRAND CONTEXT: {bp_line}\n\n" + prompt_body
    try:
        plan = str(fn(prompt_body, system=system) or "").strip()
    except Exception:
        plan = ""
    if not plan:
        plan = _offline_plan(topic)
        offline = True

    saved_path = ""
    if out_dir is not None:
        out_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        path = out_dir / f"squad-{stamp}-{_slug(topic)}.md"
        header = f"# Business Squad Plan: {topic}\n\n"
        path.write_text(header + plan + "\n", encoding="utf-8")
        saved_path = str(path)

    text = plan
    if saved_path:
        text += f"\n\nSaved: {saved_path}"
    return {
        "ok": True,
        "idea": topic,
        "offline_template": offline,
        "sources": len(sources),
        "path": saved_path,
        "plan": plan,
        "text": text,
    }
