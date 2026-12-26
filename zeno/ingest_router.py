"""Smart 'Paste / Drop Anything' auto-classifier and local importer."""
from __future__ import annotations

import csv
import io
import re

from .suites import attendance_summary, parse_cards_from_text


def classify_content(text: str, filename: str = "") -> str:
    raw = (text or "").strip()
    low = raw.lower()
    fname = (filename or "").lower()
    if re.fullmatch(r"https?://\S+", raw):
        return "product_url"
    if re.search(r"^\s*[^,\n]+,\s*(?:p|a|l|present|absent|late)\s*(?:$|\n|;)", raw, re.I | re.M):
        return "attendance_csv"
    header_line = raw.splitlines()[0].lower() if raw else ""
    if ("trade_type" in header_line or "transaction_type" in header_line) and \
            ("quantity" in header_line or "traded_quantity" in header_line) and \
            ("symbol" in header_line or "tradingsymbol" in header_line or "instrument" in header_line):
        return "broker_tradebook"
    if ("symbol" in low and "entry" in low and "pnl" in low) or fname.endswith("trades.csv"):
        return "trade_csv"
    if parse_cards_from_text(raw):
        return "study_notes"
    if any(w in low for w in ("circular", "parents", "principal", "assembly", "school notice")):
        return "school_notice"
    return "general_note"


def auto_ingest(
    text: str,
    *,
    filename: str = "",
    subject: str = "General",
    second_brain=None,
    suite=None,
) -> dict:
    """Classify pasted/dropped content and take the safest helpful local action."""
    raw = (text or "").strip()
    if not raw:
        return {"ok": False, "detail": "Paste some text, CSV rows, notes, or a URL first."}
    kind = classify_content(raw, filename)

    if kind == "attendance_csv":
        summary = attendance_summary(raw)
        if not summary.get("ok"):
            return {"ok": False, "kind": kind, "detail": str(summary.get("detail"))}
        msg = (
            f"Attendance detected: {summary['present']} present, {summary['late']} late, "
            f"{summary['absent']} absent ({summary['attendance_pct']}%)."
        )
        if summary["absent_names"]:
            msg += f" Absent: {', '.join(summary['absent_names'])}."
        return {"ok": True, "kind": kind, "data": summary, "detail": msg}

    if kind == "broker_tradebook":
        if suite is None:
            return {"ok": False, "kind": kind,
                    "detail": "Broker tradebook needs the workspace suite to store fills."}
        from .tradebook import import_tradebook

        res = import_tradebook(suite, raw)
        return {"ok": bool(res.get("ok")), "kind": kind,
                "detail": res.get("text") or str(res.get("detail"))}

    if kind == "trade_csv":
        rows = list(csv.DictReader(io.StringIO(raw)))
        logged = 0
        net = 0.0
        wins = 0
        for row in rows[:50]:
            norm = {str(k or "").strip().lower(): str(v or "").strip() for k, v in row.items()}
            try:
                pnl = float(norm.get("pnl") or 0)
                net += pnl
                if pnl > 0:
                    wins += 1
                if suite is not None and norm.get("symbol") and norm.get("entry"):
                    side = "short" if norm.get("side", "").lower().startswith("s") else "long"
                    qty = max(0.0001, float(norm.get("qty") or norm.get("quantity") or 1))
                    entry = float(norm["entry"])
                    stop = float(norm.get("stop") or (entry * 0.98 if side == "long" else entry * 1.02))
                    tid = suite.journal_log(norm["symbol"], side, entry, stop, qty, strategy=norm.get("strategy", "csv-import"))
                    if norm.get("exit") or norm.get("exit_price"):
                        suite.journal_close(tid, float(norm.get("exit") or norm.get("exit_price")))
                    logged += 1
            except ValueError:
                continue
        wr = round(wins / len(rows) * 100.0, 1) if rows else 0.0
        return {
            "ok": True,
            "kind": kind,
            "detail": f"Trade CSV analyzed: {len(rows)} row(s), win rate ~{wr}%, net PnL {round(net, 2)}, logged {logged} trade(s).",
            "logged": logged,
            "net_pnl": round(net, 2),
        }

    if kind == "study_notes":
        pairs = parse_cards_from_text(raw)
        added = 0
        if suite is not None:
            for q, a in pairs:
                try:
                    suite.card_add(subject, q, a)
                    added += 1
                except ValueError:
                    continue
        if second_brain is not None:
            second_brain.save("study", filename or f"{subject} Notes", raw[:4000], kind="note", source="auto-ingest")
        return {
            "ok": True,
            "kind": kind,
            "cards_added": added,
            "detail": f"Study notes detected: created {added} flashcard(s) in '{subject}' and saved notes to Second Brain.",
        }

    if kind == "school_notice":
        nid = None
        if suite is not None:
            nid = suite.notice_save("notice", filename or "Imported School Notice", "All", raw[:4000])
        if second_brain is not None:
            second_brain.save("admin", filename or "Imported School Notice", raw[:4000], kind="policy", source="auto-ingest")
        return {
            "ok": True,
            "kind": kind,
            "notice_id": nid,
            "detail": f"School notice detected: saved draft notice #{nid} and stored copy in School Admin knowledge.",
        }

    if kind == "product_url":
        if second_brain is not None:
            second_brain.save("ecommerce", f"Product Link: {raw[:60]}", f"Saved link to evaluate margin, competitors, and ad hooks:\n{raw}", kind="note", source=raw)
        return {
            "ok": True,
            "kind": kind,
            "detail": f"URL saved to Ecommerce notes: {raw}. Ask Zeno to run competitor pricing or profit math.",
        }

    entry_id = None
    if second_brain is not None:
        entry_id = second_brain.save("general", filename or raw.splitlines()[0][:60], raw[:6000], kind="note", source="auto-ingest")
    return {
        "ok": True,
        "kind": kind,
        "entry_id": entry_id,
        "detail": f"Saved as general knowledge note #{entry_id} in Second Brain.",
    }
