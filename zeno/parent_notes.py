"""Weak-subject parent notes from marks.

Pure over marks rows ({student, subject, score, max_score, created_at}):
uses each student's latest mark per subject, finds the weakest subject,
measures it against the class average, and drafts one short message a
teacher can send home.
"""
from __future__ import annotations


def _latest(marks) -> dict:
    best: dict = {}
    for row in marks or []:
        if not isinstance(row, dict):
            continue
        try:
            student = str(row["student"]).strip()
            subject = str(row["subject"]).strip()
            pct = float(row["score"]) / float(row["max_score"]) * 100.0
        except (KeyError, TypeError, ValueError, ZeroDivisionError):
            continue
        key = (student, subject)
        stamp = float(row.get("created_at") or 0)
        if key not in best or stamp >= best[key]["stamp"]:
            best[key] = {"student": student, "subject": subject,
                         "pct": round(pct, 1), "stamp": stamp}
    return best


def weak_subject_notes(marks, *, pass_pct: float = 40.0) -> dict:
    latest = _latest(marks)
    if not latest:
        return {"ok": False, "detail": "No marks yet. Add: `marks add <student> | <subject> | <score> | <max>`."}
    class_avg: dict[str, list] = {}
    for row in latest.values():
        class_avg.setdefault(row["subject"], []).append(row["pct"])
    averages = {s: round(sum(v) / len(v), 1) for s, v in class_avg.items()}
    by_student: dict[str, list] = {}
    for row in latest.values():
        by_student.setdefault(row["student"], []).append(row)
    notes = []
    for student in sorted(by_student):
        rows = sorted(by_student[student], key=lambda r: r["pct"])
        weak = rows[0]
        avg = averages.get(weak["subject"], 0.0)
        gap = round(weak["pct"] - avg, 1)
        below_pass = weak["pct"] < pass_pct
        tone = ("needs urgent support" if below_pass else
                "needs a small push" if gap < -10 else "is keeping up")
        draft = (f"Hello, this is a note about {student}. Latest marks show "
                 f"{weak['subject']} at {weak['pct']}% (class average {avg}%) — the weakest "
                 f"subject right now. Suggested: 15 minutes of daily {weak['subject']} practice "
                 f"and one short quiz this weekend. Happy to share details.")
        notes.append({"student": student, "weakest": weak["subject"],
                      "pct": weak["pct"], "class_avg": avg, "gap": gap,
                      "below_pass": below_pass, "tone": tone, "draft": draft})
    lines = [f"Parent notes ({len(notes)} student(s), pass line {pass_pct:g}%):"]
    for note in notes:
        lines.append(f"• {note['student']}: weakest {note['weakest']} {note['pct']}% "
                     f"(class {note['class_avg']}%) — {note['tone']}")
        lines.append(f"  Draft: {note['draft']}")
    return {"ok": True, "text": "\n".join(lines), "notes": notes,
            "class_averages": averages}
