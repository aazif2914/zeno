"""Operational suites for Business/Founders, Traders, School Management, and Students.

Uses its own SQLite database (data/workspace_suite.sqlite3) with short-lived
connections so Windows never hits locked-file cleanup errors and every tool
persists real structured data instead of flat chat notes.
"""
from __future__ import annotations

import csv
import io
import re
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import date
from math import isfinite
from pathlib import Path

from .config import DATA_DIR

DEAL_STAGES = ("lead", "contacted", "proposal", "won", "lost")
NOTICE_KINDS = ("circular", "notice", "lesson", "event")
NOTICE_STATUSES = ("draft", "approved", "archived")
LEITNER_DAYS = {1: 1, 2: 3, 3: 7, 4: 14, 5: 30}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS deals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    company TEXT NOT NULL DEFAULT '',
    stage TEXT NOT NULL DEFAULT 'lead',
    value REAL NOT NULL DEFAULT 0.0,
    next_action TEXT NOT NULL DEFAULT '',
    due_date TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS trade_journal (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol TEXT NOT NULL,
    side TEXT NOT NULL,
    entry REAL NOT NULL,
    stop REAL NOT NULL,
    target REAL,
    qty REAL NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',
    exit_price REAL,
    pnl REAL,
    strategy TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL,
    closed_at REAL
);
CREATE TABLE IF NOT EXISTS school_notices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL DEFAULT 'notice',
    title TEXT NOT NULL,
    audience TEXT NOT NULL DEFAULT 'All',
    body TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'draft',
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS flashcards (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subject TEXT NOT NULL DEFAULT 'General',
    question TEXT NOT NULL,
    answer TEXT NOT NULL,
    box INTEGER NOT NULL DEFAULT 1,
    next_review_at REAL NOT NULL,
    reviews INTEGER NOT NULL DEFAULT 0,
    correct INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS assignments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subject TEXT NOT NULL DEFAULT 'General',
    title TEXT NOT NULL,
    due_date TEXT NOT NULL DEFAULT '',
    priority TEXT NOT NULL DEFAULT 'normal',
    status TEXT NOT NULL DEFAULT 'pending',
    notes TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS invoices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    customer TEXT NOT NULL,
    amount REAL NOT NULL,
    due_date TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'issued',
    issued_at REAL NOT NULL,
    paid_at REAL
);
CREATE TABLE IF NOT EXISTS invoice_imports (
    customer_key TEXT NOT NULL, reference TEXT NOT NULL, invoice_id INTEGER UNIQUE NOT NULL,
    currency TEXT NOT NULL, tax TEXT, PRIMARY KEY(customer_key, reference)
);
CREATE TABLE IF NOT EXISTS marks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student TEXT NOT NULL,
    subject TEXT NOT NULL,
    score REAL NOT NULL,
    max_score REAL NOT NULL,
    exam TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS syllabus (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subject TEXT NOT NULL,
    chapter TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    created_at REAL NOT NULL,
    done_at REAL,
    UNIQUE(subject, chapter)
);
CREATE TABLE IF NOT EXISTS syllabus_exams (
    subject TEXT PRIMARY KEY,
    exam_date TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS timetable (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    teacher TEXT NOT NULL,
    day TEXT NOT NULL DEFAULT 'daily',
    period INTEGER NOT NULL,
    klass TEXT NOT NULL DEFAULT '',
    UNIQUE(teacher, day, period)
);
CREATE TABLE IF NOT EXISTS quotes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    customer TEXT NOT NULL,
    amount REAL NOT NULL,
    sent_date TEXT NOT NULL DEFAULT '',
    valid_until TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'open',
    note TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS inventory (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    qty REAL NOT NULL DEFAULT 0,
    low_at REAL NOT NULL DEFAULT 0,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS expenses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    description TEXT NOT NULL,
    amount REAL NOT NULL,
    expense_date TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT 'general',
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS broker_fills (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    fingerprint TEXT NOT NULL UNIQUE,
    symbol TEXT NOT NULL,
    side TEXT NOT NULL,
    qty REAL NOT NULL,
    price REAL NOT NULL,
    traded_at TEXT NOT NULL DEFAULT '',
    trade_id TEXT NOT NULL DEFAULT '',
    imported_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    domain TEXT NOT NULL DEFAULT 'business',
    title TEXT NOT NULL,
    rationale TEXT NOT NULL DEFAULT '',
    expected_outcome TEXT NOT NULL DEFAULT '',
    review_date TEXT NOT NULL DEFAULT '',
    actual_outcome TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'open',
    created_at REAL NOT NULL,
    reviewed_at REAL
);
"""


def position_size(
    account: float,
    risk_pct: float,
    entry: float,
    stop: float,
    target: float | None = None,
) -> dict:
    """Exact risk-based position sizing (simulation/planning math only)."""
    acct = float(account)
    rpct = float(risk_pct)
    ep = float(entry)
    sp = float(stop)
    if not all(map(isfinite, (acct, rpct, ep, sp))) or min(acct, rpct, ep, sp) <= 0 or rpct > 100:
        return {"ok": False, "detail": "Enter positive, finite values and a risk percentage no greater than 100."}
    stop_dist = abs(ep - sp)
    if stop_dist <= 0:
        return {"ok": False, "detail": "Entry and stop price must be different."}
    risk_amount = acct * (rpct / 100.0)
    qty = risk_amount / stop_dist
    notional = qty * ep
    stop_pct = stop_dist / ep * 100.0
    if not all(map(isfinite, (qty, notional, stop_pct))):
        return {"ok": False, "detail": "The calculated size exceeds the supported range."}
    out = {
        "ok": True,
        "side": "long" if ep > sp else "short",
        "account": round(acct, 2),
        "risk_pct": round(rpct, 2),
        "risk_amount": round(risk_amount, 2),
        "entry": ep,
        "stop": sp,
        "stop_distance": round(stop_dist, 6),
        "stop_pct": round(stop_pct, 2),
        "units": round(qty, 6),
        "position_value": round(notional, 2),
    }
    if target is not None:
        tp = float(target)
        reward_dist = tp - ep if ep > sp else ep - tp
        if not isfinite(tp) or tp <= 0 or reward_dist <= 0:
            return {"ok": False, "detail": "Target must be above entry for a long plan or below entry for a short plan."}
        reward_amount, ratio = reward_dist * qty, reward_dist / stop_dist
        if not all(map(isfinite, (reward_amount, ratio))):
            return {"ok": False, "detail": "The calculated reward exceeds the supported range."}
        out["target"] = tp
        out["reward_amount"] = round(reward_amount, 2)
        out["risk_reward"] = round(ratio, 2)
    return out


def draft_circular(
    title: str,
    audience: str,
    body: str,
    *,
    date_str: str = "",
    sender: str = "School Administration",
) -> str:
    when = (date_str or "").strip() or date.today().isoformat()
    return (
        f"CIRCULAR / NOTICE\n"
        f"Date: {when}\n"
        f"To: {audience.strip() or 'All Students & Parents'}\n"
        f"Subject: {title.strip()}\n\n"
        f"{body.strip()}\n\n"
        f"Issued by: {sender.strip() or 'School Administration'}\n"
        f"Status: DRAFT — review and approve before distribution."
    )


def draft_lesson_plan(subject: str, topic: str, grade: str, duration_min: int = 45) -> str:
    mins = max(15, min(180, int(duration_min or 45)))
    intro = max(2, mins // 9)
    core = practice = mins // 3
    wrap = mins - intro - core - practice
    return (
        f"LESSON PLAN — {subject.strip()}: {topic.strip()} (Grade {grade.strip()})\n"
        f"Duration: {mins} minutes\n\n"
        f"1. Hook & Prior Recall ({intro} min)\n"
        f"   - Ask 1 quick question linking last class to {topic.strip()}.\n"
        f"2. Core Concept ({core} min)\n"
        f"   - Explain key principles of {topic.strip()} and walk through 1 worked example.\n"
        f"3. Guided Practice ({practice} min)\n"
        f"   - Students solve 2–3 graduated exercises individually or in pairs.\n"
        f"4. Exit Check & Next Step ({wrap} min)\n"
        f"   - 2-question quick check to verify mastery; assign focused follow-up practice."
    )


def attendance_summary(records_text: str) -> dict:
    """Summarize CSV lines `Name,Status` (present/absent/late) without inventing data."""
    rows = list(csv.reader(io.StringIO((records_text or "").replace(";", "\n"))))
    present = absent = late = ignored = 0
    absent_names: list[str] = []
    for row in rows:
        if len(row) < 2:
            if any(row):
                ignored += 1
            continue
        name = row[0].strip()
        status = row[1].strip().lower()
        if name.lower() in ("name", "student") and status in ("status", "attendance"):
            continue
        if not name:
            ignored += 1
        elif status in ("p", "present"):
            present += 1
        elif status in ("a", "absent"):
            absent += 1
            absent_names.append(name)
        elif status in ("l", "late"):
            late += 1
        else:
            ignored += 1
    total = present + absent + late
    if total == 0:
        return {"ok": False, "detail": "No valid rows found. Format: Name,P|A|L per line or separated by ';'."}
    pct = round(((present + late) / total) * 100.0, 1)
    return {
        "ok": True,
        "total": total,
        "present": present,
        "absent": absent,
        "late": late,
        "attendance_pct": pct,
        "ignored": ignored,
        "absent_names": absent_names,
    }


def parse_cards_from_text(text: str) -> list[tuple[str, str]]:
    """Deterministically extract Q/A or Term: Definition pairs from notes."""
    pairs: list[tuple[str, str]] = []
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    i = 0
    while i < len(lines):
        ln = lines[i]
        m_q = re.match(r"^(?:Q|Question)\s*[:.-]\s*(.+)$", ln, re.I)
        if m_q and i + 1 < len(lines):
            m_a = re.match(r"^(?:A|Answer)\s*[:.-]\s*(.+)$", lines[i + 1], re.I)
            if m_a:
                pairs.append((m_q.group(1).strip(), m_a.group(1).strip()))
                i += 2
                continue
        if ":" in ln and not ln.startswith(("http://", "https://")):
            left, right = ln.split(":", 1)
            if 2 <= len(left.strip()) <= 100 and 3 <= len(right.strip()) <= 400:
                pairs.append((f"What is {left.strip()}?", right.strip()))
        i += 1
    return pairs[:50]


class WorkspaceSuite:
    """Persistent operational suites backed by workspace_suite.sqlite3."""

    def __init__(self, db_path: Path | str | None = None):
        self._is_memory = str(db_path) == ":memory:"
        self.db_path = Path(":memory:") if self._is_memory else (
            Path(db_path) if db_path is not None else DATA_DIR / "workspace_suite.sqlite3"
        )
        if not self._is_memory:
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._mem_conn = (
            sqlite3.connect(":memory:", check_same_thread=False) if self._is_memory else None
        )
        if self._mem_conn is not None:
            self._mem_conn.row_factory = sqlite3.Row
        with self._connect() as conn:
            conn.executescript(_SCHEMA)

    @contextmanager
    def _connect(self):
        with self._lock:
            if self._mem_conn is not None:
                yield self._mem_conn
                self._mem_conn.commit()
                return
            conn = sqlite3.connect(str(self.db_path), timeout=5.0)
            conn.row_factory = sqlite3.Row
            try:
                yield conn
                conn.commit()
            finally:
                conn.close()

    def close(self) -> None:
        with self._lock:
            if self._mem_conn is not None:
                try:
                    self._mem_conn.close()
                except Exception:
                    pass
                self._mem_conn = None

    # ── Business / CRM pipeline ─────────────────────────────────────────────

    def deal_add(
        self,
        name: str,
        company: str = "",
        value: float = 0.0,
        due_date: str = "",
        next_action: str = "",
        stage: str = "lead",
        notes: str = "",
    ) -> int:
        clean_name = (name or "").strip()[:160]
        if not clean_name:
            raise ValueError("Deal or contact name is required.")
        st = (stage or "lead").strip().lower()
        if st not in DEAL_STAGES:
            st = "lead"
        amount = float(value or 0)
        if not isfinite(amount) or amount < 0:
            raise ValueError("Estimated value must be a finite, nonnegative amount.")
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO deals(name, company, stage, value, next_action, due_date, notes, updated_at) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (clean_name, (company or "").strip()[:120], st, amount,
                 (next_action or "").strip()[:240], (due_date or "").strip()[:20],
                 (notes or "").strip()[:600], time.time()),
            )
            return int(cur.lastrowid)

    def deal_update_stage(self, deal_id: int, stage: str) -> bool:
        st = (stage or "").strip().lower()
        if st not in DEAL_STAGES:
            raise ValueError(f"Stage must be one of: {', '.join(DEAL_STAGES)}.")
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE deals SET stage=?, updated_at=? WHERE id=?",
                (st, time.time(), int(deal_id)),
            )
            return cur.rowcount > 0

    def deal_list(self, stage: str | None = None, limit: int = 40) -> list[dict]:
        lim = max(1, min(200, int(limit)))
        with self._connect() as conn:
            if stage:
                rows = conn.execute(
                    "SELECT * FROM deals WHERE stage=? ORDER BY updated_at DESC LIMIT ?",
                    (stage.strip().lower(), lim),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM deals ORDER BY updated_at DESC LIMIT ?",
                    (lim,),
                ).fetchall()
        return [dict(r) for r in rows]

    def deal_due(self, today: str | None = None) -> list[dict]:
        cutoff = today or date.today().isoformat()
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM deals WHERE stage NOT IN ('won','lost') "
                "AND due_date != '' AND due_date <= ? ORDER BY due_date ASC",
                (cutoff,),
            ).fetchall()
        return [dict(r) for r in rows]

    def deal_summary(self) -> dict:
        with self._connect() as conn:
            stages = conn.execute("SELECT stage, COUNT(*) AS count, SUM(value) AS value FROM deals GROUP BY stage").fetchall()
        by_stage = {s: 0 for s in DEAL_STAGES}
        open_value = won_value = 0.0
        for d in stages:
            by_stage[d["stage"]] = d["count"]
            if d["stage"] == "won":
                won_value += float(d["value"])
            elif d["stage"] != "lost":
                open_value += float(d["value"])
        return {
            "total": sum(by_stage.values()),
            "by_stage": by_stage,
            "open_value": round(open_value, 2),
            "won_value": round(won_value, 2),
            "due_today": len(self.deal_due()),
        }

    # ── Invoice ledger (payment chase) ──────────────────────────────────────

    def invoice_add(self, customer: str, amount: float, due_date: str = "",
                    note: str = "") -> int:
        name = (customer or "").strip()[:160]
        if not name:
            raise ValueError("Customer name is required.")
        amt = float(amount or 0)
        if not isfinite(amt) or amt <= 0:
            raise ValueError("Invoice amount must be a positive number.")
        due = (due_date or "").strip()[:20]
        if due:
            try:
                date.fromisoformat(due)
            except ValueError:
                raise ValueError("Due date must be YYYY-MM-DD.")
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO invoices(customer, amount, due_date, note, issued_at) "
                "VALUES (?,?,?,?,?)",
                (name, amt, due, (note or "").strip()[:300], time.time()),
            )
            return int(cur.lastrowid)

    def invoice_list(self, status: str | None = None, limit: int = 60) -> list[dict]:
        lim = max(1, min(200, int(limit)))
        with self._connect() as conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM invoices WHERE status=? ORDER BY due_date ASC, id DESC LIMIT ?",
                    (status.strip().lower(), lim),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM invoices ORDER BY due_date ASC, id DESC LIMIT ?",
                    (lim,),
                ).fetchall()
        return [dict(r) for r in rows]

    def import_invoice(self, customer, reference, amount, currency, due, tax):
        """One external invoice reference per customer, even after a restart."""
        identity=(" ".join(customer.casefold().split()),reference.upper())
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                existing=conn.execute(
                    "SELECT i.id,i.amount,i.due_date,x.currency,x.tax FROM invoice_imports x "
                    "JOIN invoices i ON i.id=x.invoice_id WHERE customer_key=? AND reference=?",identity
                ).fetchone()
                if existing:
                    if tuple(existing)[1:] != (float(amount),due,currency,tax):
                        raise ValueError("That invoice reference already has different terms. Check Invoices.")
                    return existing[0],False
                cur=conn.execute(
                    "INSERT INTO invoices(customer,amount,due_date,note,issued_at) VALUES(?,?,?,?,?)",
                    (customer,float(amount),due,f"{reference} · {currency} · tax {tax or 'unknown'}",time.time()))
                conn.execute("INSERT INTO invoice_imports VALUES(?,?,?,?,?)",(*identity,cur.lastrowid,currency,tax))
                return cur.lastrowid,True
            except Exception:
                conn.rollback()
                raise

    def receivables(self):
        with self._connect() as conn:
            return [dict(r) for r in conn.execute(
                "SELECT i.id,i.amount,i.due_date,x.currency,x.tax FROM invoices i "
                "LEFT JOIN invoice_imports x ON i.id=x.invoice_id WHERE i.status='issued' ORDER BY i.due_date")]

    def invoice_mark_paid(self, invoice_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE invoices SET status='paid', paid_at=? WHERE id=? AND status='issued'",
                (time.time(), int(invoice_id)),
            )
            return cur.rowcount > 0

    def invoice_summary(self) -> dict:
        with self._connect() as conn:
            groups=conn.execute(
                "SELECT COALESCE(x.currency,'unspecified') AS code, i.status, SUM(i.amount) AS total "
                "FROM invoices i LEFT JOIN invoice_imports x ON i.id=x.invoice_id GROUP BY code,i.status").fetchall()
            mixed=len({r["code"] for r in groups})>1
            row = conn.execute(
                "SELECT COUNT(*) AS n, COALESCE(SUM(amount),0) AS total FROM invoices WHERE status='issued'"
            ).fetchone()
            paid = conn.execute(
                "SELECT COUNT(*) AS n, COALESCE(SUM(amount),0) AS total FROM invoices WHERE status='paid'"
            ).fetchone()
        return {"outstanding_count": row["n"], "outstanding_total": None if mixed else round(float(row["total"]), 2),
                "paid_count": paid["n"], "paid_total": None if mixed else round(float(paid["total"]), 2),
                "by_currency":[dict(r) for r in groups]}

    # ── Marks (parent notes) ────────────────────────────────────────────────

    def mark_add(self, student: str, subject: str, score: float, max_score: float,
                 exam: str = "") -> int:
        who = (student or "").strip()[:120]
        subj = (subject or "").strip()[:80]
        if not who or not subj:
            raise ValueError("Student and subject are required.")
        sc, mx = float(score), float(max_score)
        if not isfinite(sc) or not isfinite(mx) or mx <= 0 or sc < 0 or sc > mx:
            raise ValueError("Marks need 0 <= score <= max (max positive).")
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO marks(student, subject, score, max_score, exam, created_at) "
                "VALUES (?,?,?,?,?,?)",
                (who, subj, sc, mx, (exam or "").strip()[:80], time.time()),
            )
            return int(cur.lastrowid)

    def marks_list(self, student: str | None = None) -> list[dict]:
        with self._connect() as conn:
            if student:
                rows = conn.execute("SELECT * FROM marks WHERE student=? ORDER BY created_at ASC",
                                    (student.strip(),)).fetchall()
            else:
                rows = conn.execute("SELECT * FROM marks ORDER BY created_at ASC").fetchall()
        return [dict(r) for r in rows]

    # ── Syllabus coverage ───────────────────────────────────────────────────

    def syllabus_add(self, subject: str, chapter: str, done: bool = False) -> dict:
        subj = (subject or "").strip()[:80]
        chap = (chapter or "").strip()[:160]
        if not subj or not chap:
            raise ValueError("Subject and chapter are both required.")
        now = time.time()
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO syllabus(subject, chapter, status, created_at, done_at) "
                "VALUES (?,?,?,?,?) ON CONFLICT(subject, chapter) DO UPDATE SET "
                "status=excluded.status, done_at=excluded.done_at",
                (subj, chap, "done" if done else "pending", now, now if done else None),
            )
            row = conn.execute("SELECT * FROM syllabus WHERE subject=? AND chapter=?",
                               (subj, chap)).fetchone()
        return dict(row)

    def syllabus_mark(self, subject: str, chapter: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE syllabus SET status='done', done_at=? WHERE subject=? AND chapter=? "
                "AND status != 'done'", (time.time(), (subject or "").strip(), (chapter or "").strip()))
            return cur.rowcount > 0

    def syllabus_set_exam(self, subject: str, exam_date: str) -> None:
        from datetime import date as _date

        subj = (subject or "").strip()[:80]
        if not subj:
            raise ValueError("Subject is required.")
        try:
            _date.fromisoformat((exam_date or "").strip())
        except ValueError:
            raise ValueError("Exam date must be YYYY-MM-DD.")
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO syllabus_exams(subject, exam_date) VALUES (?,?) "
                "ON CONFLICT(subject) DO UPDATE SET exam_date=excluded.exam_date",
                (subj, exam_date.strip()),
            )

    def syllabus_list(self, subject: str | None = None) -> list[dict]:
        with self._connect() as conn:
            if subject:
                rows = conn.execute("SELECT * FROM syllabus WHERE subject=? ORDER BY id ASC",
                                    (subject.strip(),)).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM syllabus ORDER BY subject ASC, id ASC").fetchall()
        return [dict(r) for r in rows]

    def syllabus_exams(self) -> dict:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM syllabus_exams").fetchall()
        return {r["subject"]: r["exam_date"] for r in rows}

    # ── Timetable (substitute planning) ─────────────────────────────────────

    DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")

    def timetable_add(self, teacher: str, day: str, period: int,
                      klass: str = "") -> dict:
        name = (teacher or "").strip()[:80]
        if not name:
            raise ValueError("Teacher name is required.")
        d = (day or "daily").strip().lower()[:3]
        if d == "dai":
            d = "daily"
        elif d not in self.DAYS:
            raise ValueError("Day must be mon..sun or daily.")
        try:
            p = int(period)
        except (TypeError, ValueError):
            raise ValueError("Period must be a number (1-12).")
        if not 1 <= p <= 12:
            raise ValueError("Period must be 1-12.")
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO timetable(teacher, day, period, klass) VALUES (?,?,?,?) "
                "ON CONFLICT(teacher, day, period) DO UPDATE SET klass=excluded.klass",
                (name, d, p, (klass or "").strip()[:40]),
            )
            row = conn.execute(
                "SELECT * FROM timetable WHERE teacher=? AND day=? AND period=?",
                (name, d, p)).fetchone()
        return dict(row)

    def timetable_list(self, day: str | None = None) -> list[dict]:
        with self._connect() as conn:
            if day:
                rows = conn.execute(
                    "SELECT * FROM timetable WHERE day IN (?, 'daily') "
                    "ORDER BY period ASC, teacher ASC", (day.strip().lower()[:3],)).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM timetable ORDER BY day ASC, period ASC, teacher ASC").fetchall()
        return [dict(r) for r in rows]

    # ── Quotes (validity nudges) ────────────────────────────────────────────

    def quote_add(self, customer: str, amount: float, valid: str = "",
                  note: str = "") -> int:
        from datetime import timedelta

        name = (customer or "").strip()[:160]
        if not name:
            raise ValueError("Customer name is required.")
        amt = float(amount or 0)
        if not isfinite(amt) or amt <= 0:
            raise ValueError("Quote amount must be a positive number.")
        today = date.today()
        v = (valid or "15").strip()
        if v.isdigit():
            until = today + timedelta(days=int(v))
        else:
            try:
                until = date.fromisoformat(v)
            except ValueError:
                raise ValueError("Validity must be a day count (e.g. 15) or YYYY-MM-DD.")
            if until < today:
                raise ValueError("That validity date is already in the past.")
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO quotes(customer, amount, sent_date, valid_until, note, created_at) "
                "VALUES (?,?,?,?,?,?)",
                (name, amt, today.isoformat(), until.isoformat(),
                 (note or "").strip()[:300], time.time()),
            )
            return int(cur.lastrowid)

    def quote_list(self, status: str | None = None, limit: int = 100) -> list[dict]:
        lim = max(1, min(500, int(limit)))
        with self._connect() as conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM quotes WHERE status=? ORDER BY valid_until ASC, id DESC LIMIT ?",
                    (status.strip().lower(), lim),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM quotes ORDER BY valid_until ASC, id DESC LIMIT ?", (lim,)
                ).fetchall()
        return [dict(r) for r in rows]

    def quote_set_status(self, quote_id: int, status: str) -> bool:
        st = (status or "").strip().lower()
        if st not in ("open", "accepted", "lost"):
            raise ValueError("Quote status must be open, accepted or lost.")
        with self._connect() as conn:
            cur = conn.execute("UPDATE quotes SET status=? WHERE id=?", (st, int(quote_id)))
            return cur.rowcount > 0

    # ── Inventory (low-stock alerts) ────────────────────────────────────────

    def inventory_set(self, name: str, qty: float, low_at: float = 0) -> dict:
        item = (name or "").strip()[:120]
        if not item:
            raise ValueError("Item name is required.")
        q = float(qty)
        threshold = float(low_at or 0)
        if not isfinite(q) or not isfinite(threshold) or q < 0 or threshold < 0:
            raise ValueError("Quantity and low-stock level must be nonnegative numbers.")
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO inventory(name, qty, low_at, updated_at) VALUES (?,?,?,?) "
                "ON CONFLICT(name) DO UPDATE SET qty=excluded.qty, "
                "low_at=excluded.low_at, updated_at=excluded.updated_at",
                (item, q, threshold, time.time()),
            )
            row = conn.execute("SELECT * FROM inventory WHERE name=?", (item,)).fetchone()
        return dict(row)

    def inventory_adjust(self, name: str, delta: float) -> dict | None:
        item = (name or "").strip()[:120]
        d = float(delta)
        if not isfinite(d):
            raise ValueError("Adjustment must be a finite number.")
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM inventory WHERE name=?", (item,)).fetchone()
            if not row:
                return None
            new_qty = max(0.0, float(row["qty"]) + d)
            conn.execute("UPDATE inventory SET qty=?, updated_at=? WHERE id=?",
                         (new_qty, time.time(), row["id"]))
            updated = conn.execute("SELECT * FROM inventory WHERE id=?", (row["id"],)).fetchone()
        return dict(updated)

    def inventory_list(self) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM inventory ORDER BY name ASC").fetchall()
        return [dict(r) for r in rows]

    def inventory_low(self) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM inventory WHERE low_at > 0 AND qty <= low_at ORDER BY name ASC"
            ).fetchall()
        return [dict(r) for r in rows]

    # ── Expenses (books export) ─────────────────────────────────────────────

    def expense_add(self, description: str, amount: float, expense_date: str = "",
                    category: str = "general") -> int:
        desc = (description or "").strip()[:200]
        if not desc:
            raise ValueError("Expense description is required.")
        amt = float(amount or 0)
        if not isfinite(amt) or amt <= 0:
            raise ValueError("Expense amount must be a positive number.")
        when = (expense_date or "").strip()[:10] or date.today().isoformat()
        try:
            date.fromisoformat(when)
        except ValueError:
            raise ValueError("Expense date must be YYYY-MM-DD.")
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO expenses(description, amount, expense_date, category, created_at) "
                "VALUES (?,?,?,?,?)",
                (desc, amt, when, (category or "general").strip()[:40].lower(), time.time()),
            )
            return int(cur.lastrowid)

    def expense_list(self, start: str | None = None, end: str | None = None,
                     limit: int = 500) -> list[dict]:
        lim = max(1, min(5000, int(limit)))
        clauses, params = [], []
        if start:
            clauses.append("expense_date >= ?")
            params.append(str(start)[:10])
        if end:
            clauses.append("expense_date <= ?")
            params.append(str(end)[:10])
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM expenses" + where + " ORDER BY expense_date ASC, id ASC LIMIT ?",
                (*params, lim),
            ).fetchall()
        return [dict(r) for r in rows]

    def journal_all(self) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM trade_journal ORDER BY created_at ASC").fetchall()
        return [dict(r) for r in rows]

    def invoice_all(self) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM invoices ORDER BY issued_at ASC").fetchall()
        return [dict(r) for r in rows]

    # ── Broker fills (tradebook import) ─────────────────────────────────────

    def broker_fill_add(self, fingerprint: str, symbol: str, side: str, qty: float,
                        price: float, traded_at: str = "", trade_id: str = "") -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT OR IGNORE INTO broker_fills(fingerprint, symbol, side, qty, price, "
                "traded_at, trade_id, imported_at) VALUES (?,?,?,?,?,?,?,?)",
                (str(fingerprint), str(symbol).upper()[:20], str(side)[:8],
                 float(qty), float(price), str(traded_at)[:30], str(trade_id)[:60], time.time()),
            )
            return cur.rowcount > 0

    def broker_fill_list(self, limit: int = 5000) -> list[dict]:
        lim = max(1, min(5000, int(limit)))
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM broker_fills ORDER BY traded_at ASC, id ASC LIMIT ?", (lim,)
            ).fetchall()
        return [dict(r) for r in rows]

    # ── Trading Journal ─────────────────────────────────────────────────────

    def journal_log(
        self,
        symbol: str,
        side: str,
        entry: float,
        stop: float,
        qty: float,
        *,
        target: float | None = None,
        strategy: str = "",
        notes: str = "",
    ) -> int:
        sym = (symbol or "").strip().upper()[:20]
        sd = (side or "").strip().lower()
        if not sym or sd not in ("long", "short"):
            raise ValueError("Provide a symbol and side (long or short).")
        prices = [float(entry), float(stop), float(qty)]
        if target is not None:
            prices.append(float(target))
        if not all(isfinite(value) and value > 0 for value in prices):
            raise ValueError("Prices and quantity must be positive, finite numbers.")
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO trade_journal(symbol, side, entry, stop, target, qty, strategy, notes, created_at) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (sym, sd, float(entry), float(stop), float(target) if target else None,
                 float(qty), (strategy or "").strip()[:120], (notes or "").strip()[:600], time.time()),
            )
            return int(cur.lastrowid)

    def journal_close(self, trade_id: int, exit_price: float) -> dict | None:
        xp = float(exit_price)
        if not isfinite(xp) or xp <= 0:
            raise ValueError("Exit price must be a positive, finite number.")
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM trade_journal WHERE id=?", (int(trade_id),)).fetchone()
            if not row:
                return None
            if row["status"] != "open":
                raise ValueError("This journal entry is already closed.")
            sign = 1.0 if row["side"] == "long" else -1.0
            pnl = round((xp - float(row["entry"])) * float(row["qty"]) * sign, 4)
            if not isfinite(pnl):
                raise ValueError("The calculated PnL exceeds the supported range.")
            updated_count = conn.execute(
                "UPDATE trade_journal SET status='closed', exit_price=?, pnl=?, closed_at=? WHERE id=? AND status='open'",
                (xp, pnl, time.time(), int(trade_id)),
            ).rowcount
            if not updated_count:
                raise ValueError("This journal entry is already closed.")
            updated = conn.execute("SELECT * FROM trade_journal WHERE id=?", (int(trade_id),)).fetchone()
            return dict(updated) if updated else None

    def journal_list(self, status: str | None = None, limit: int = 40) -> list[dict]:
        lim = max(1, min(200, int(limit)))
        with self._connect() as conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM trade_journal WHERE status=? ORDER BY created_at DESC LIMIT ?",
                    (status.strip().lower(), lim),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM trade_journal ORDER BY created_at DESC LIMIT ?",
                    (lim,),
                ).fetchall()
        return [dict(r) for r in rows]

    def journal_stats(self) -> dict:
        with self._connect() as conn:
            stats = conn.execute("""
                SELECT COUNT(*) AS total,
                    COUNT(CASE WHEN status='open' THEN 1 END) AS open_count,
                    COUNT(CASE WHEN status='closed' AND pnl IS NOT NULL THEN 1 END) AS closed_count,
                    COUNT(CASE WHEN status='closed' AND pnl > 0 THEN 1 END) AS wins,
                    SUM(CASE WHEN status='closed' AND pnl > 0 THEN pnl ELSE 0 END) AS gross_win,
                    SUM(CASE WHEN status='closed' AND pnl < 0 THEN -pnl ELSE 0 END) AS gross_loss
                FROM trade_journal
            """).fetchone()
        closed = stats["closed_count"]
        gross_win, gross_loss = stats["gross_win"] or 0, stats["gross_loss"] or 0
        return {
            "total": stats["total"],
            "open": stats["open_count"],
            "closed": closed,
            "win_rate_pct": round(stats["wins"] / closed * 100.0, 1) if closed else 0.0,
            "net_pnl": round(gross_win - gross_loss, 2),
            "profit_factor": round(gross_win / gross_loss, 2) if gross_loss > 0 else None,
        }

    # ── School Management & Teachers ────────────────────────────────────────

    def notice_save(self, kind: str, title: str, audience: str, body: str) -> int:
        knd = (kind or "notice").strip().lower()
        if knd not in NOTICE_KINDS:
            knd = "notice"
        clean_title = (title or "").strip()[:180]
        clean_body = (body or "").strip()[:8000]
        if not clean_title or not clean_body:
            raise ValueError("Title and body are required.")
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO school_notices(kind, title, audience, body, status, created_at) "
                "VALUES (?,?,?,?,'draft',?)",
                (knd, clean_title, (audience or "All").strip()[:120], clean_body, time.time()),
            )
            return int(cur.lastrowid)

    def notice_list(self, limit: int = 30) -> list[dict]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM school_notices ORDER BY created_at DESC LIMIT ?",
                (max(1, min(100, int(limit))),),
            ).fetchall()
        return [dict(r) for r in rows]

    def notice_set_status(self, notice_id: int, status: str) -> bool:
        st = (status or "").strip().lower()
        if st not in NOTICE_STATUSES:
            raise ValueError(f"Status must be one of: {', '.join(NOTICE_STATUSES)}.")
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE school_notices SET status=? WHERE id=?", (st, int(notice_id))
            )
            return cur.rowcount > 0

    # ── Student Flashcards & Assignments ────────────────────────────────────

    def card_add(self, subject: str, question: str, answer: str) -> int:
        q = (question or "").strip()[:400]
        a = (answer or "").strip()[:800]
        if not q or not a:
            raise ValueError("Question and answer are required.")
        now = time.time()
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO flashcards(subject, question, answer, box, next_review_at, created_at) "
                "VALUES (?,?,?,1,?,?)",
                ((subject or "General").strip()[:80], q, a, now, now),
            )
            return int(cur.lastrowid)

    def card_due(self, subject: str | None = None, limit: int = 10, now: float | None = None) -> list[dict]:
        ts = time.time() if now is None else float(now)
        lim = max(1, min(50, int(limit)))
        with self._connect() as conn:
            if subject:
                rows = conn.execute(
                    "SELECT * FROM flashcards WHERE lower(subject)=? AND next_review_at <= ? "
                    "ORDER BY box ASC, next_review_at ASC LIMIT ?",
                    (subject.strip().lower(), ts, lim),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM flashcards WHERE next_review_at <= ? "
                    "ORDER BY box ASC, next_review_at ASC LIMIT ?",
                    (ts, lim),
                ).fetchall()
        return [dict(r) for r in rows]

    def card_review(self, card_id: int, got_it: bool, now: float | None = None) -> dict | None:
        ts = time.time() if now is None else float(now)
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM flashcards WHERE id=?", (int(card_id),)).fetchone()
            if not row:
                return None
            new_box = min(5, int(row["box"]) + 1) if got_it else 1
            next_due = ts + LEITNER_DAYS[new_box] * 86400
            conn.execute(
                "UPDATE flashcards SET box=?, next_review_at=?, reviews=reviews+1, correct=correct+? WHERE id=?",
                (new_box, next_due, 1 if got_it else 0, int(card_id)),
            )
            updated = conn.execute("SELECT * FROM flashcards WHERE id=?", (int(card_id),)).fetchone()
            return dict(updated) if updated else None

    def card_stats(self, now: float | None = None) -> dict:
        ts = time.time() if now is None else float(now)
        with self._connect() as conn:
            total = int(conn.execute("SELECT COUNT(*) FROM flashcards").fetchone()[0])
            due = int(conn.execute("SELECT COUNT(*) FROM flashcards WHERE next_review_at <= ?", (ts,)).fetchone()[0])
            mastered = int(conn.execute("SELECT COUNT(*) FROM flashcards WHERE box >= 4").fetchone()[0])
        return {"total": total, "due": due, "mastered": mastered}

    def assignment_add(self, subject: str, title: str, due_date: str = "", priority: str = "normal", notes: str = "") -> int:
        clean_title = (title or "").strip()[:180]
        if not clean_title:
            raise ValueError("Assignment or exam title is required.")
        prio = (priority or "normal").strip().lower()
        if prio not in ("low", "normal", "high"):
            prio = "normal"
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO assignments(subject, title, due_date, priority, status, notes, created_at) "
                "VALUES (?,?,?,?,'pending',?,?)",
                ((subject or "General").strip()[:80], clean_title, (due_date or "").strip()[:20],
                 prio, (notes or "").strip()[:400], time.time()),
            )
            return int(cur.lastrowid)

    def assignment_done(self, assignment_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE assignments SET status='done' WHERE id=?", (int(assignment_id),)
            )
            return cur.rowcount > 0

    def assignment_list(self, include_done: bool = False, limit: int = 40) -> list[dict]:
        lim = max(1, min(200, int(limit)))
        with self._connect() as conn:
            if include_done:
                rows = conn.execute(
                    "SELECT * FROM assignments ORDER BY status DESC, due_date ASC LIMIT ?", (lim,)
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM assignments WHERE status='pending' ORDER BY due_date ASC, created_at ASC LIMIT ?",
                    (lim,),
                ).fetchall()
        return [dict(r) for r in rows]

    # ── Decision Log & Outcome Review ───────────────────────────────────────

    def decision_add(
        self,
        title: str,
        rationale: str = "",
        expected_outcome: str = "",
        review_date: str = "",
        domain: str = "business",
    ) -> int:
        clean_title = (title or "").strip()[:180]
        if not clean_title:
            raise ValueError("Decision title is required.")
        with self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO decisions(domain, title, rationale, expected_outcome, review_date, status, created_at) "
                "VALUES (?,?,?,?,?,'open',?)",
                ((domain or "business").strip().lower()[:40], clean_title,
                 (rationale or "").strip()[:600], (expected_outcome or "").strip()[:400],
                 (review_date or "").strip()[:20], time.time()),
            )
            return int(cur.lastrowid)

    def decision_list(self, status: str | None = None, limit: int = 30) -> list[dict]:
        lim = max(1, min(200, int(limit)))
        with self._connect() as conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM decisions WHERE status=? ORDER BY created_at DESC LIMIT ?",
                    (status.strip().lower(), lim),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM decisions ORDER BY created_at DESC LIMIT ?", (lim,)
                ).fetchall()
        return [dict(r) for r in rows]

    def decision_due(self, today: str | None = None) -> list[dict]:
        cutoff = today or date.today().isoformat()
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM decisions WHERE status='open' AND review_date != '' "
                "AND review_date <= ? ORDER BY review_date ASC",
                (cutoff,),
            ).fetchall()
        return [dict(r) for r in rows]

    def decision_review(self, decision_id: int, actual_outcome: str, *, second_brain=None) -> dict | None:
        outcome = (actual_outcome or "").strip()[:800]
        if not outcome:
            raise ValueError("Outcome summary is required.")
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM decisions WHERE id=?", (int(decision_id),)).fetchone()
            if not row:
                return None
            conn.execute(
                "UPDATE decisions SET actual_outcome=?, status='reviewed', reviewed_at=? WHERE id=?",
                (outcome, time.time(), int(decision_id)),
            )
            updated = dict(conn.execute("SELECT * FROM decisions WHERE id=?", (int(decision_id),)).fetchone())
        if second_brain is not None:
            try:
                second_brain.save(
                    domain=updated["domain"] or "business",
                    kind="insight",
                    title=f"Decision lesson: {updated['title']}"[:160],
                    content=(
                        f"Decision: {updated['title']}\n"
                        f"Expected: {updated['expected_outcome'] or 'n/a'}\n"
                        f"Actual outcome: {outcome}"
                    ),
                    tags="decision-log,lesson",
                    source="decision-review",
                )
            except Exception:
                pass
        return updated

    # ── Mode-Aware Briefing ─────────────────────────────────────────────────

    def briefing_text(self, mode_id: str = "default", second_brain=None) -> str:
        key = (mode_id or "default").strip().lower()
        if key == "business":
            ds = self.deal_summary()
            due = self.deal_due()
            due_part = f" Top follow-up: {due[0]['name']}." if due else ""
            rev_due = self.decision_due()
            dec_part = f" {len(rev_due)} decision review(s) due." if rev_due else ""
            return (
                f"Business briefing: {ds['total']} deal(s) tracked, open pipeline {ds['open_value']}, "
                f"won {ds['won_value']}, {ds['due_today']} follow-up(s) due or overdue.{due_part}{dec_part}"
            )
        if key == "trader":
            js = self.journal_stats()
            return (
                f"Trading briefing: {js['open']} open trade(s), {js['closed']} closed, "
                f"win rate {js['win_rate_pct']}%, net PnL {js['net_pnl']}. "
                "Size your risk before every entry."
            )
        if key == "school":
            notices = self.notice_list(limit=30)
            drafts = sum(1 for n in notices if n.get("status") == "draft")
            return (
                f"School briefing: {len(notices)} notice(s)/lesson plan(s) saved, "
                f"{drafts} draft(s) waiting for review and approval."
            )
        if key == "student":
            cs = self.card_stats()
            exams = self.assignment_list(include_done=False, limit=10)
            next_exam = f" Next up: {exams[0]['subject']} — {exams[0]['title']}." if exams else ""
            return (
                f"Study briefing: {cs['due']} flashcard(s) due now, {cs['mastered']} mastered, "
                f"{len(exams)} pending exam(s)/assignment(s).{next_exam}"
            )
        ds = self.deal_summary()
        cs = self.card_stats()
        js = self.journal_stats()
        return (
            f"Daily briefing: {ds['due_today']} business follow-up(s) due, "
            f"{js['open']} open trade(s), {cs['due']} flashcard(s) due."
        )

    # ── Reports ─────────────────────────────────────────────────────────────

    def report_markdown(self, section: str, second_brain=None) -> str:
        key = (section or "business").strip().lower()
        if key == "business":
            ds = self.deal_summary()
            deals = self.deal_list(limit=30)
            lines = [
                f"- Total deals: {ds['total']} (Open value: {ds['open_value']}, Won value: {ds['won_value']})",
                f"- Follow-ups due today or overdue: {ds['due_today']}",
                "",
            ]
            for d in deals:
                lines.append(f"- #{d['id']} [{d['stage']}] **{d['name']}** ({d['company'] or 'n/a'}) — value {d['value']} | due {d['due_date'] or 'unset'} | {d['next_action']}")
            if second_brain is not None:
                lines.extend(["", "## Business Knowledge (Second Brain)", second_brain.format_markdown("business")])
            return "\n".join(lines)
        if key == "trader":
            js = self.journal_stats()
            trades = self.journal_list(limit=30)
            lines = [
                f"- Trades: {js['total']} ({js['open']} open, {js['closed']} closed)",
                f"- Win rate: {js['win_rate_pct']}% | Net PnL: {js['net_pnl']} | Profit factor: "
                f"{js['profit_factor'] if js['profit_factor'] is not None else 'no losses recorded'}",
                "",
            ]
            for t in trades:
                lines.append(f"- #{t['id']} [{t['status']}] {t['symbol']} {t['side']} qty={t['qty']} entry={t['entry']} stop={t['stop']} pnl={t['pnl']}")
            if second_brain is not None:
                lines.extend(["", "## Trading Knowledge (Second Brain)", second_brain.format_markdown("trading")])
            return "\n".join(lines)
        if key == "school":
            notices = self.notice_list(limit=30)
            lines = [f"- Notices/circulars/lessons saved: {len(notices)}", ""]
            for n in notices:
                lines.append(f"- #{n['id']} [{n['kind']}/{n['status']}] **{n['title']}** (To: {n['audience']})")
            if second_brain is not None:
                lines.extend(["", "## School Policy & Admin (Second Brain)", second_brain.format_markdown("admin")])
            return "\n".join(lines)
        if key == "student":
            cs = self.card_stats()
            exams = self.assignment_list(include_done=False, limit=30)
            lines = [
                f"- Flashcards: {cs['total']} total, {cs['due']} due, {cs['mastered']} mastered (Box 4–5)",
                f"- Pending assignments/exams: {len(exams)}",
                "",
            ]
            for e in exams:
                lines.append(f"- #{e['id']} [{e['priority']}] **{e['subject']}** — {e['title']} (due: {e['due_date'] or 'unset'})")
            if second_brain is not None:
                lines.extend(["", "## Study Notes (Second Brain)", second_brain.format_markdown("study")])
            return "\n".join(lines)
        if second_brain is not None:
            return second_brain.format_markdown(None if key == "brain2" else key)
        return "No report data available."
