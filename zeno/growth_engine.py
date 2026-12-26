"""Multi-platform content & growth engine (IG, X, Shorts/TikTok, LinkedIn, Email).

Uses native format structures per platform, auto-injects active
``brand_profile`` identity, runs an anti-slop filter to strip AI clichés,
and queues drafts honestly into ``content_queue.py`` as ``pending_approval``.
"""
from __future__ import annotations

import re

_SLOP_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bin today'?s fast-paced world\b,?\s*", re.I),
    re.compile(r"\bgame[- ]changer\b", re.I),
    re.compile(r"\bunlock the power of\b", re.I),
    re.compile(r"\bdelve into\b", re.I),
    re.compile(r"\brevolutioniz(?:e|ing)\b", re.I),
    re.compile(r"\bunleash\b", re.I),
    re.compile(r"\btapestry\b", re.I),
    re.compile(r"\belevate your\b", re.I),
)


def strip_slop(text: str) -> str:
    """Remove common generic AI filler phrases without mangling meaning."""
    out = str(text or "")
    for pat in _SLOP_PATTERNS:
        out = pat.sub("", out)
    out = re.sub(r"[ \t]{2,}", " ", out)
    out = re.sub(r"\n{3,}", "\n\n", out)
    return out.strip()


def _brand_ctx() -> dict[str, str]:
    try:
        from .brand_profile import load_brand_profile

        bp = load_brand_profile()
        return {
            "org": str(bp.get("org_name") or "").strip(),
            "audience": str(bp.get("audience") or "your target buyers").strip(),
            "offer": str(bp.get("offer") or "your core offer").strip(),
            "tone": str(bp.get("tone") or "direct").strip(),
        }
    except Exception:
        return {"org": "", "audience": "your target buyers", "offer": "your core offer", "tone": "direct"}


def repurpose_topic(topic: str, *, queue_all: bool = False, data_dir=None) -> dict:
    """Turn one topic/idea into native drafts for 5 platforms + email hook."""
    idea = strip_slop((topic or "").strip())
    if not idea:
        raise ValueError("Provide a topic or product idea to repurpose.")

    ctx = _brand_ctx()
    aud = ctx["audience"]
    sig = f" ({ctx['org']})" if ctx["org"] else ""

    assets: dict[str, str] = {
        "instagram_reel": strip_slop(
            f"[0-1.5s Visual Hook] Stop doing {idea} the hard way.\n"
            f"[2-10s Problem] Most {aud} lose time and margin guessing on {idea}.\n"
            f"[10-25s Shift] Here is the simple 3-step fix: measure the exact bottleneck, strip what wastes cash, track one weekly number.\n"
            f"[25-35s CTA] Comment 'PLAN' and I'll send the checklist{sig}."
        ),
        "instagram_carousel": strip_slop(
            f"Slide 1: Why {idea} stalls for most {aud}\n"
            f"Slide 2: Mistake #1 — chasing volume before checking margin\n"
            f"Slide 3: Mistake #2 — copying advice meant for a different stage\n"
            f"Slide 4: The clean framework (3 numbers to track weekly)\n"
            f"Slide 5: Real proof / before-after metric (fill your own number)\n"
            f"Slide 6: First move you can finish in 20 minutes today\n"
            f"Slide 7: Save this for your weekly review. DM 'GUIDE' if you want help{sig}."
        ),
        "x_thread": strip_slop(
            f"1/ Most {aud} get {idea} backwards.\n"
            f"Here's the blunt breakdown (and what actually moves the needle):\n\n"
            f"2/ Fix the economics first. Revenue without contribution margin is just expensive busywork.\n\n"
            f"3/ Cut the noise to 1 channel, 1 offer, and 1 weekly metric.\n\n"
            f"4/ Audit every week: keep what converts, kill what only gets clicks.\n\n"
            f"5/ Which part of {idea} is slowing you down right now? Reply and I'll break it down."
        ),
        "youtube_short": strip_slop(
            f"[Hook 0-2s] Don't spend another week on {idea} until you check this.\n"
            f"[Body 2-25s] Everyone talks about tactics, almost nobody checks the math. "
            f"For {aud}, fixing the core bottleneck beats adding 5 more tools.\n"
            f"[Loop/CTA 25-35s] Start with one test today — pinned comment has the checklist."
        ),
        "linkedin": strip_slop(
            f"A blunt lesson on {idea} for {aud}:\n\n"
            f"Adding more effort rarely fixes a broken system.\n"
            f"What works consistently:\n"
            f"- Define the single metric that proves progress.\n"
            f"- Remove one step before adding a new tool.\n"
            f"- Review the numbers every 7 days — no guessing.\n\n"
            f"What's the biggest bottleneck you're seeing with {idea} right now?"
        ),
        "email_hook": strip_slop(
            f"Subject: Quick fix for {idea}\n\n"
            f"Most {aud} lose unnecessary time on {idea}. "
            f"Here's the short version of what we focus on{sig}: fix the unit math, simplify the process, and measure weekly. "
            f"Reply 'YES' if you want the 1-page breakdown."
        ),
    }

    queued_ids: list[int] = []
    if queue_all:
        from .content_queue import enqueue_post

        for channel, content in assets.items():
            res = enqueue_post(channel, content, data_dir=data_dir)
            if res.get("ok"):
                queued_ids.append(int(res["item"]["id"]))

    lines = [f"Multi-Platform Campaign Pack — {idea}"]
    for ch, body in assets.items():
        lines.append(f"\n### {ch.replace('_', ' ').title()}\n{body}")
    if queued_ids:
        lines.append(f"\nQueued {len(queued_ids)} draft(s) in content_queue as pending_approval (IDs: {queued_ids}).")
    else:
        lines.append("\nTip: use `repurpose queue <topic>` to drop all 6 drafts straight into your Approval content queue.")

    return {
        "ok": True,
        "topic": idea,
        "assets": assets,
        "queued_ids": queued_ids,
        "text": "\n".join(lines),
    }
