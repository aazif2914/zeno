"""Clean self-contained printable HTML exports (school circulars & study sheets)."""
from __future__ import annotations

import html
import re
from datetime import datetime
from pathlib import Path

from .config import DATA_DIR


def export_printable_html(
    title: str,
    body: str,
    *,
    subtitle: str = "",
    footer: str = "Generated locally by Zeno",
    out_dir: Path | None = None,
) -> dict:
    """Write a safe, HTML-escaped printable document into data/reports/."""
    target_dir = Path(out_dir) if out_dir is not None else DATA_DIR / "reports"
    target_dir.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r"[^a-z0-9]+", "-", (title or "document").lower()).strip("-")[:48] or "document"
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    dest = target_dir / f"{slug}-{stamp}.html"

    esc_title = html.escape((title or "Zeno Document").strip())
    esc_sub = html.escape(subtitle.strip()) if subtitle else ""
    esc_footer = html.escape(footer.strip())
    paragraphs = [
        f"<p>{html.escape(line)}</p>"
        for line in (body or "").splitlines()
        if line.strip()
    ]
    doc = (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        f"<title>{esc_title}</title>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        "<style>"
        "body{font-family:'Segoe UI',system-ui,sans-serif;max-width:760px;margin:32px auto;padding:0 20px;color:#0f172a;line-height:1.6}"
        "header{border-bottom:2px solid #0f172a;padding-bottom:12px;margin-bottom:20px}"
        "h1{margin:0 0 6px;font-size:24px}"
        ".sub{color:#475569;font-size:14px;margin:0}"
        "p{margin:0 0 10px}"
        "footer{margin-top:32px;padding-top:10px;border-top:1px solid #cbd5e1;color:#64748b;font-size:12px}"
        ".print-btn{margin-bottom:16px;padding:8px 14px;border:1px solid #0f172a;background:#0f172a;color:#fff;border-radius:6px;cursor:pointer}"
        "@media print{.print-btn{display:none}body{margin:0;max-width:none}}"
        "</style></head><body>"
        "<button class='print-btn' onclick='window.print()'>Print / Save as PDF</button>"
        f"<header><h1>{esc_title}</h1>"
        + (f"<p class='sub'>{esc_sub}</p>" if esc_sub else "")
        + f"<p class='sub'>{datetime.now().strftime('%B %d, %Y · %H:%M')}</p></header>"
        + "".join(paragraphs)
        + f"<footer>{esc_footer}</footer></body></html>"
    )
    dest.write_text(doc, encoding="utf-8")
    return {"ok": True, "path": str(dest), "name": dest.name, "bytes": dest.stat().st_size}
