"""Substitute planning: absent teachers -> uncovered periods + best cover.

Pure over timetable rows ({teacher, day, period, klass}): a slot is
uncovered when its teacher is absent; the cover suggestion is a teacher
who is present, free that period, and carries the least load today.
"""
from __future__ import annotations

from collections import Counter

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def plan_substitutes(absent, timetable, *, day: str) -> dict:
    absent_set = {a.strip().lower() for a in absent or [] if str(a).strip()}
    day_key = (day or "").strip().lower()[:3]
    rows = [r for r in timetable or []
            if isinstance(r, dict) and str(r.get("day", "")).lower() in (day_key, "daily")]
    if not rows:
        return {"ok": False, "detail": f"No timetable rows for {day_key}. Add them with `timetable add`."}
    display = {}
    for row in rows:
        display.setdefault(str(row["teacher"]).lower(), str(row["teacher"]))
    present = [name for low, name in display.items() if low not in absent_set]
    busy: dict[int, set] = {}
    for row in rows:
        if str(row["teacher"]).lower() not in absent_set:
            busy.setdefault(int(row["period"]), set()).add(str(row["teacher"]).lower())
    load = Counter()
    for row in rows:
        low = str(row["teacher"]).lower()
        if low in absent_set:
            continue
        load[low] += 1
    uncovered = sorted(
        (r for r in rows if str(r["teacher"]).lower() in absent_set),
        key=lambda r: (int(r["period"]), str(r.get("klass") or "")))
    plans = []
    for slot in uncovered:
        period = int(slot["period"])
        candidates = [name for name in present if name.lower() not in busy.get(period, set())]
        candidates.sort(key=lambda name: (load[name.lower()], name.lower()))
        cover = candidates[0] if candidates else ""
        plans.append({"period": period, "klass": slot.get("klass") or "",
                      "absent_teacher": slot["teacher"], "cover": cover})
        if cover:
            load[cover.lower()] += 1
            busy.setdefault(period, set()).add(cover.lower())
    lines = [f"Substitute plan ({day_key}) — {len(plans)} uncovered period(s):"]
    for plan in plans:
        who = f"→ {plan['cover']}" if plan["cover"] else "→ NO FREE TEACHER"
        lines.append(f"• P{plan['period']} {plan['klass']} (was {plan['absent_teacher']}) {who}")
    free_now = [name for name in present if load[name.lower()] == 0]
    if free_now:
        lines.append("Free all day: " + ", ".join(sorted(free_now)[:12]))
    return {"ok": True, "text": "\n".join(lines), "plans": plans,
            "uncovered": len(plans),
            "without_cover": sum(1 for plan in plans if not plan["cover"])}
