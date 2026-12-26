"""Fast, deterministic natural-language intent rewriter (zero LLM latency).

Turns everyday spoken sentences into ZenO's structured commands so users never
have to memorize pipe syntax (``|``) or exact prefixes. Only matches clear,
high-confidence patterns; ambiguous chat passes straight through untouched.
"""
from __future__ import annotations

import re

_URL_RE = re.compile(
    r"\b((?:https?://)?(?:[a-z0-9-]+\.)+[a-z]{2,}(?:/[^\s,;.!?]*)?)",
    re.I,
)
_PHONE_RE = re.compile(r"(\+?\d[\d\s().-]{6,18}\d)")
_AMOUNT_RE = re.compile(
    r"((?:₹|\$|€|£|INR|USD|EUR|GBP|Rs\.?)\s*\d[\d,]*(?:\.\d{1,2})?|\d[\d,]*(?:\.\d{1,2})?\s*(?:dollars|usd|inr|rupees|euros|pounds))",
    re.I,
)


def rewrite_natural_intent(text: str) -> str:
    """Return a canonical ZenO command when ``text`` clearly asks for one.

    If no high-confidence action matches, returns the original ``text``.
    """
    raw = (text or "").strip()
    if not raw:
        return raw
    low = raw.lower()

    # Already canonical — leave untouched (except natural "call <num> to <goal>" without pipe).
    canonical_prefixes = (
        "invoice ",
        "inspect site ",
        "send email ",
        "launch squad ",
        "night prep",
        "good night",
        "goodnight",
        "self upgrade ",
        "upgrade yourself ",
        "dev task ",
        "agy task ",
        "antigravity task ",
        "coding status",
        "dev status",
    )
    if (low.startswith("call ") and "|" in raw) or any(
        low == p.strip() or low.startswith(p) for p in canonical_prefixes
    ):
        return raw

    # Guard: never hijack open-ended questions asking for explanations/reasoning.
    if re.match(r"^(?:why|how|explain|what\s+if|teach\s+me|should\s+i)\b", low):
        return raw

    # 1. Night prep / morning pack / today receipt / alerts / briefing
    if re.search(r"\b(what\s+did\s+you\s+do\s+today|today'?s?\s+(?:recap|receipt|summary|activity)|activity\s+today)\b", low):
        return "today summary"
    if re.search(r"\b(check\s+(?:my\s+)?alerts|any\s+alerts|alerts\s+waiting)\b", low):
        return "alerts check"
    if re.search(r"\b(prep(?:are)?\s+my\s+morning|wrap\s+up\s+(?:for\s+)?tonight|morning\s+(?:approval\s+)?pack|night\s+routine)\b", low):
        return "night prep"
    if re.search(r"^(?:wake\s+up(?:\s+zeno)?|morning\s+(?:report|brief(?:ing)?|update|check)|give\s+me\s+(?:my\s+)?(?:morning\s+)?brief(?:ing)?|daily\s+update|what'?s\s+on\s+my\s+plate)[.!?]*$", low):
        return "briefing"
    if re.search(r"^(?:who\s+hasn'?t\s+paid|any\s+overdue\s+(?:invoices?|payments?)|overdue\s+(?:invoices?|payments?)|pending\s+payments?)[.!?]*$", low):
        return "payment"
    if re.search(r"^(?:any\s+follow[- ]?ups?\s+(?:due|overdue)?|follow[- ]?ups?\s+due|who\s+do\s+i\s+(?:need\s+to\s+)?follow\s+up(?:\s+with)?)[.!?]*$", low):
        return "followup"

    # 2. Coding engine status
    if re.search(r"\b(which|what)\s+(?:coding|dev)\s+(?:agents?|engines?|tools?|clis?)\b|\b(?:is|check)\s+(?:opencode|antigravity|agy)\s+(?:ready|installed|available)\b", low):
        return "coding status"

    # 3. Website stack inspection ("reverse engineer igloo.inc", "check the stack of linear.app")
    if re.search(r"\b(reverse\s+engineer|inspect\s+(?:the\s+)?(?:site|website|stack)|(?:tech|frontend)\s+stack\s+(?:of|for)|what(?:'s| is)\s+.+\s+built\s+(?:with|on))\b", low):
        m = _URL_RE.search(raw)
        if m:
            url = m.group(1).rstrip(".,!?)")
            return f"inspect site {url}"

    # 4. Self-upgrade with natural wording
    m_up = re.match(
        r"^(?:please\s+)?(?:can you\s+)?(?:add|build)\s+(?:a\s+|an\s+|the\s+)?(.+?)\s+(?:to|into|for)\s+(?:your\s+(?:interface|ui|app|code|codebase|self)|yourself)\.?$",
        raw,
        re.I,
    )
    if m_up:
        feature = m_up.group(1).strip()
        return f"self upgrade add {feature}"
    m_agy = re.match(
        r"^(?:please\s+)?use\s+(antigravity|agy|opencode)\s+to\s+(.+)$",
        raw,
        re.I,
    )
    if m_agy:
        eng = m_agy.group(1).lower()
        task = m_agy.group(2).strip().rstrip(".")
        return f"agy task {task}" if eng in ("agy", "antigravity") else f"dev task {task}"

    # 5. Invoice draft from natural speech
    # e.g. "draft an invoice for Mike Johnson for $2,500 for AI build"
    if re.search(r"\b(?:draft|create|make|write)\s+(?:an?\s+|new\s+)?invoice\s+(?:for|to)\b", low):
        amt_m = _AMOUNT_RE.search(raw)
        client_m = re.search(r"\binvoice\s+(?:for|to)\s+(.+?)(?=\s+(?:for|of|at)\s+(?:₹|\$|€|£|INR|USD|EUR|GBP|Rs\.?|\d)|$)", raw, re.I)
        if amt_m and client_m:
            client = client_m.group(1).strip(" ,.;:-")
            amount = amt_m.group(1).strip()
            after = raw[amt_m.end():].strip()
            reason_m = re.match(r"^(?:for|regarding|on|covering)\s+(.+)$", after, re.I)
            reason = reason_m.group(1).strip(" .") if reason_m else "Services rendered"
            if client:
                return f"invoice {client} | {amount} | {reason}"

    # 6. Outbound call script from natural speech
    # e.g. "call +1 555-234-5678 to book a table for 3 at 8 pm"
    m_call = re.match(
        r"^(?:please\s+)?(?:call|dial|ring)\s+" + _PHONE_RE.pattern + r"\s+(?:to|and|about|regarding)\s+(.+)$",
        raw,
        re.I,
    )
    if m_call:
        phone = m_call.group(1).strip()
        goal = m_call.group(2).strip(" .")
        if phone and goal:
            return f"call {phone} | {goal}"

    # 7. Business squad / launch plan
    m_sq = re.match(
        r"^(?:please\s+)?(?:build|make|create|run|spin\s+up)\s+(?:a\s+)?(?:business\s+squad|launch\s+plan|go[- ]to[- ]market\s+plan)\s+(?:for|on|about)\s+(.+)$",
        raw,
        re.I,
    )
    if m_sq:
        idea = m_sq.group(1).strip(" .")
        if idea:
            return f"launch squad {idea}"

    # 8. Outbound email from natural speech
    # e.g. "email john@acme.com about invoice | Please find attached"
    m_em = re.match(
        r"^(?:please\s+)?(?:send\s+(?:an?\s+)?email\s+to|email)\s+([^@\s]+@[^@\s]+\.[^@\s]+)\s+(?:about|subject|regarding)\s+([^|]+?)\s+(?:saying|body|with message)\s+(.+)$",
        raw,
        re.I,
    )
    if m_em:
        to_addr = m_em.group(1).strip()
        subj = m_em.group(2).strip(" ,.;:-")
        body = m_em.group(3).strip()
        if to_addr and subj and body:
            return f"send email {to_addr} | {subj} | {body}"

    return raw
