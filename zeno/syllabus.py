"""Syllabus coverage: chapters done vs pending against an exam date.

Pure over syllabus rows ({subject, chapter, status, created_at, done_at}):
the pace is the subject's own history (done chapters per active day), so
the projection says honestly whether you finish before the exam.
"""
from __future__ import annotations

import math
from datetime import date, datetime, timedelta


def _as_date(value) -> date | None:
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def plan_subject(subject: str, chapters, exam_date: str = "", today: str | None = None) -> dict:
    today_d = _as_date(today) or date.today()
    rows = [c for c in chapters or [] if isinstance(c, dict)]
    total = len(rows)
    done = [c for c in rows if c.get("status") == "done"]
    remaining = total - len(done)
    info = {"subject": subject, "total": total, "done": len(done),
            "remaining": remaining, "exam": exam_date, "days_left": None,
            "need_per_day": None, "projected": "", "late_days": 0, "status": "no_data"}
    if not total:
        return info
    exam_d = _as_date(exam_date)
    if exam_d:
        info["days_left"] = (exam_d - today_d).days
        if remaining:
            info["need_per_day"] = round(remaining / max(1, info["days_left"]), 2)
    if done:
        starts = []
        for chapter in rows:
            try:
                if chapter.get("created_at"):
                    starts.append(datetime.fromtimestamp(float(chapter["created_at"])).date())
            except (TypeError, ValueError, OSError):
                continue
        first = min(starts) if starts else today_d
        active_days = max(1, (today_d - first).days)
        per_day = len(done) / active_days
        projected_days = remaining / per_day if remaining else 0
        projected = today_d + timedelta(days=math.ceil(projected_days))
        info["projected"] = projected.isoformat()
        if exam_d:
            info["late_days"] = (projected - exam_d).days
            info["status"] = "behind" if info["late_days"] > 0 else "on_track"
        else:
            info["status"] = "projected"
    elif exam_d:
        info["status"] = "no_history"
    return info


def _line(info: dict) -> str:
    head = f"• {info['subject']}: {info['done']}/{info['total']} done, {info['remaining']} left"
    if info.get("exam"):
        head += f", exam {info['exam']}"
        if info.get("days_left") is not None:
            head += f" ({info['days_left']} days)"
    if info["status"] == "behind":
        return head + (f". At your pace you finish ~{info['projected']} → "
                       f"{info['late_days']} days late. Speed up: "
                       f"need {info['need_per_day']}/day.")
    if info["status"] == "on_track":
        return head + (f". At your pace you finish ~{info['projected']} → "
                       f"{-info['late_days']} days spare.")
    if info["status"] == "no_history":
        return head + f". Nothing done yet → need {info['need_per_day']}/day."
    if info["status"] == "projected":
        return head + (f". At your pace you finish ~{info['projected']} "
                       "(set an exam date to compare).")
    return head + ". Set an exam date: `syllabus exam <subject> | <YYYY-MM-DD>`."


def coverage_report(chapters, exams, today: str | None = None) -> str:
    rows = [c for c in chapters or [] if isinstance(c, dict)]
    if not rows:
        return ("No syllabus tracked yet. Add chapters: "
                "`syllabus add <subject> | <chapter>`.")
    by_subject: dict[str, list] = {}
    for row in rows:
        by_subject.setdefault(str(row.get("subject") or "General"), []).append(row)
    lines = ["Syllabus coverage:"]
    for subject in sorted(by_subject):
        info = plan_subject(subject, by_subject[subject],
                            (exams or {}).get(subject, ""), today=today)
        lines.append(_line(info))
    return "\n".join(lines)
