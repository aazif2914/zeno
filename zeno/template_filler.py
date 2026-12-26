"""Local document template filler (draft only — never legal advice).

Fills built-in or user-supplied ``{{placeholder}}`` templates using active
``brand_profile`` defaults, flags any missing placeholders honestly, and writes
printable Markdown files to ``data/documents/``.
"""
from __future__ import annotations

import datetime
import re
from pathlib import Path

_PLACEHOLDER_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_]+)\s*\}\}")

BUILTIN_TEMPLATES: dict[str, tuple[str, str]] = {
    "parent_consent": (
        "Parent / Guardian Consent Form",
        (
            "# Parent / Guardian Consent Form — {{org_name}}\n\n"
            "**Date:** {{date}}\n"
            "**Event / Activity:** {{event}}\n"
            "**Event Date:** {{event_date}}\n\n"
            "I, parent/guardian of **{{student_name}}** (Grade {{grade}}), consent to "
            "their participation in **{{event}}**.\n\n"
            "- Emergency contact: {{phone}}\n"
            "- Notes / medical considerations: {{notes}}\n\n"
            "Parent Signature: ______________________   Date: __________\n"
        ),
    ),
    "proposal": (
        "Client Proposal Draft",
        (
            "# Proposal — {{org_name}}\n\n"
            "**Prepared for:** {{client}}\n"
            "**Date:** {{date}}\n\n"
            "## Scope\n{{scope}}\n\n"
            "## Investment\n{{currency}} {{amount}}\n\n"
            "## Timeline\n{{timeline}}\n\n"
            "Next step: reply to approve this scope and kick off onboarding.\n"
        ),
    ),
    "nda": (
        "Mutual NDA Draft",
        (
            "# Mutual Non-Disclosure Agreement (Draft)\n\n"
            "**Date:** {{date}}\n"
            "**Party A:** {{org_name}}\n"
            "**Party B:** {{counterparty}}\n"
            "**Purpose:** {{purpose}}\n\n"
            "Both parties agree to keep non-public business, technical, and financial "
            "information shared for **{{purpose}}** strictly confidential for **{{term}}**.\n\n"
            "Party A Signature: ______________________   Party B Signature: ______________________\n"
        ),
    ),
    "fee_receipt": (
        "Fee / Payment Receipt",
        (
            "# Payment Receipt — {{org_name}}\n\n"
            "**Receipt No:** {{receipt_no}}\n"
            "**Date:** {{date}}\n"
            "**Received from:** {{payer}}\n"
            "**Amount:** {{currency}} {{amount}}\n"
            "**For:** {{purpose}}\n"
            "**Payment mode:** {{mode}}\n"
        ),
    ),
}

_LEGAL_DISCLAIMER = (
    "> Draft only — not legal, financial, or tax advice. Review before signing or sending.\n\n"
)


def list_templates() -> list[str]:
    return sorted(BUILTIN_TEMPLATES.keys())


def parse_kv_pairs(raw: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for chunk in (raw or "").split(","):
        if "=" not in chunk:
            continue
        k, v = chunk.split("=", 1)
        key = k.strip().lower().replace(" ", "_")
        val = v.strip()
        if key:
            values[key] = val
    return values


def fill_template(
    template_name: str,
    fields: dict[str, str] | None = None,
    *,
    out_dir: Path | None = None,
) -> dict:
    """Fill a built-in template, flagging missing fields honestly."""
    from .brand_profile import load_brand_profile

    key = (template_name or "").strip().lower().replace(" ", "_").replace("-", "_")
    if key not in BUILTIN_TEMPLATES:
        available = ", ".join(list_templates())
        return {
            "ok": False,
            "detail": f"Unknown template '{template_name}'. Available: {available}",
            "text": f"Unknown template '{template_name}'. Available: {available}",
        }

    title, body = BUILTIN_TEMPLATES[key]
    bp = load_brand_profile()
    today = datetime.date.today().isoformat()
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    merged: dict[str, str] = {
        "org_name": str(bp.get("org_name") or "ZenO Workspace").strip(),
        "currency": str(bp.get("currency") or "USD").strip().upper(),
        "date": today,
        "receipt_no": f"RCP-{stamp}",
        "term": "2 years",
        "notes": "None",
        "mode": "Transfer",
    }
    for k, v in (fields or {}).items():
        if v is not None and str(v).strip():
            merged[str(k).strip().lower()] = str(v).strip()

    missing: list[str] = []

    def _sub(match: re.Match[str]) -> str:
        name = match.group(1)
        if name in merged and merged[name]:
            return merged[name]
        if name not in missing:
            missing.append(name)
        return f"[MISSING: {name}]"

    rendered = _LEGAL_DISCLAIMER + _PLACEHOLDER_RE.sub(_sub, body)
    saved_path = ""
    if out_dir is not None:
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / f"{key}-{stamp}.md"
        path.write_text(rendered, encoding="utf-8")
        saved_path = str(path)

    msg = f"{title} drafted."
    if missing:
        msg += f" Missing field(s): {', '.join(missing)}."
    if saved_path:
        msg += f"\nSaved: {saved_path}"
    msg += "\n\n" + rendered
    return {
        "ok": True,
        "template": key,
        "title": title,
        "missing": missing,
        "path": saved_path,
        "content": rendered,
        "text": msg,
    }
