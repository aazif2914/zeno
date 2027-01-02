"""Verified Windows recovery procedures. Only reviewed control names, never model instructions."""
from datetime import datetime
import hashlib
import json
import os
import re
import secrets
import tempfile
import time

from .mail_conversation import result
from .private_text import mask_secrets

_TASK_TYPE = "windows.buttons"
_RESERVED_NAMES = frozenset({"con", "prn", "aux", "nul",
                             *(f"com{i}" for i in range(1, 10)),
                             *(f"lpt{i}" for i in range(1, 10))})


def _fingerprint(*items):
    return hashlib.sha256(json.dumps(items, ensure_ascii=False).encode()).hexdigest()


def workspace(memory):
    return _fingerprint(str(memory.db_path.resolve()), memory.workspace_slug)


def _app(identity):
    fields = identity.split("/")
    if len(fields) != 5 or fields[-2] == "0"*64 or not all(re.fullmatch("[A-F0-9]{64}", s) for s in fields[-2:]):
        raise ValueError("I can't verify the application version. Start a fresh task.")
    return _fingerprint(*fields[-2:])


def _scope(memory, identity, window, account, steps):
    return _fingerprint(_TASK_TYPE, workspace(memory), _app(identity), window, account, steps)


def _lookup(memory, scope):
    with memory._lock:
        row = memory.conn.execute(
            "SELECT * FROM desktop_procedures WHERE scope=? AND workspace=?",
            (scope, workspace(memory))).fetchone()
    return dict(row) if row else None


def _labels(pairs):
    # Only explicit, short UI labels can become reusable. Window titles, account
    # names and the original request are excluded from the lesson.
    for pair in pairs:
        for label in pair:
            if (not re.fullmatch(r"[\w][\w .()/-]{0,55}", label)
                    or re.search(r"\d{5}|\b(?:password|token|secret|pin|api key)\b", label, re.I)
                    or mask_secrets(label) != label):
                raise ValueError("Use short, non-sensitive button and status labels for a learned fix.")


def _epoch(memory):
    with memory._lock:
        row = memory.conn.execute("SELECT generation FROM procedure_epochs WHERE workspace=?",
                                  (workspace(memory),)).fetchone()
    return row[0] if row else ""


def invalidate_pending(memory):
    # Forgetting must invalidate even an earlier proposal that had no row yet.
    memory.conn.execute("INSERT OR REPLACE INTO procedure_epochs VALUES (?,?)",
                        (workspace(memory), secrets.token_hex(16)))


def _needs_report(pairs):
    return any(re.search(r"\b(?:export(?:ed|ers?|s|ing)?|report(?:s|ed|ing)?)\b", label, re.I)
               for pair in pairs for label in pair)


def teach(memory, prior, index, instruction):
    from .desktop_tasks import parse
    originals = prior["steps"]
    if (prior.get("parent") or prior.get("procedure") or index < 1 or index != len(originals)-1
            or originals != prior.get("originals")):
        raise ValueError("Teach a fix at the unavailable final step of a fresh task with a verified prior step.")
    match = re.fullmatch(r"(.+?),?\s+check report file ([a-z][a-z0-9_-]{0,31}\.md)", instruction, re.I)
    report = match[2] if match else ""
    if report and report.rsplit(".", 1)[0].lower() in _RESERVED_NAMES:
        raise ValueError("Choose a Markdown file in a saved workspace.")
    plan = parse("In Repair, " + (match[1] if match else instruction))
    if not plan or len(plan[1]) < 2 or index + len(plan[1]) > 6:
        raise ValueError("Teach at least two verified steps. Keep the full task within six steps.")
    steps = plan[1]
    if not report and _needs_report([*originals, *steps]):
        raise ValueError("For an export, end with “, check report file report.md”.")
    if steps[-1][1] != originals[-1][1]:
        raise ValueError("The fix must verify the original final result.")
    _labels([originals[-1], *steps, ["Previous", originals[index-1][1]]])
    scope = _scope(memory, prior["identity"], prior["window"], prior.get("account", ""), originals)
    generation = _epoch(memory)
    old = _lookup(memory, scope)
    if old and old["enabled"]:
        raise ValueError("Disable the current learned fix before replacing it.")
    return steps, dict(scope=scope, workspace=workspace(memory), revision=old["revision"] if old else "", start=0,
                       failed=originals[-1][0], report=report, teaching=True, generation=generation)


def _ensure_failures_col(db) -> None:
    import sqlite3

    cols = {row[1] for row in db.execute("PRAGMA table_info(desktop_procedures)").fetchall()}
    if "failures" not in cols:
        try:
            db.execute("ALTER TABLE desktop_procedures ADD COLUMN failures INTEGER NOT NULL DEFAULT 0")
        except sqlite3.OperationalError:
            cols = {row[1] for row in db.execute("PRAGMA table_info(desktop_procedures)").fetchall()}
            if "failures" not in cols:
                raise


def record_failure(memory, fix, *, threshold: int = 3) -> dict:
    """Increment failure count for a reused fix; auto-disable after threshold."""
    if (
        not isinstance(fix, dict)
        or fix.get("teaching") is not False
        or not isinstance(fix.get("scope"), str)
        or not isinstance(fix.get("revision"), str)
        or fix.get("workspace") != workspace(memory)
    ):
        return {"failures": 0, "disabled": False}
    limit = max(1, threshold) if type(threshold) is int else 3
    key = workspace(memory)
    with memory._lock:
        if memory.conn.in_transaction:
            return {"failures": 0, "disabled": False}
        memory.conn.execute("BEGIN IMMEDIATE")
        try:
            _ensure_failures_col(memory.conn)
            row = memory.conn.execute(
                "SELECT id, failures FROM desktop_procedures WHERE scope=? AND workspace=? AND revision=? AND enabled=1",
                (fix["scope"], key, fix["revision"]),
            ).fetchone()
            if not row:
                memory.conn.rollback()
                return {"failures": 0, "disabled": False}
            prev_count = int(row[1])
            count = prev_count + 1
            disable = count >= limit
            if disable:
                cur = memory.conn.execute(
                    "UPDATE desktop_procedures SET failures=?, enabled=0, revision=? "
                    "WHERE id=? AND revision=? AND enabled=1 AND failures=?",
                    (count, secrets.token_hex(16), row[0], fix["revision"], prev_count),
                )
            else:
                cur = memory.conn.execute(
                    "UPDATE desktop_procedures SET failures=? "
                    "WHERE id=? AND revision=? AND enabled=1 AND failures=?",
                    (count, row[0], fix["revision"], prev_count),
                )
            if cur.rowcount != 1:
                memory.conn.rollback()
                return {"failures": 0, "disabled": False}
            memory.conn.commit()
            return {"failures": count, "disabled": disable}
        except Exception:
            memory.conn.rollback()
            raise


def recall(memory, identity, window, account, steps):
    if len(steps) < 2 or len(identity.split("/")) != 5 or identity.split("/")[-2] == "0"*64:
        return None
    scope = _scope(memory, identity, window, account, steps)
    saved = _lookup(memory, scope)
    if not saved or not saved["enabled"]:
        return None
    plan = json.loads(saved["steps"])
    if not saved["report"] and _needs_report([*steps, *plan]):
        return None
    return plan, dict(scope=scope, workspace=workspace(memory), revision=saved["revision"], start=len(steps)-1,
                      failed=saved["failed_button"], report=saved["report"], teaching=False,
                      id=saved["id"], successes=saved["successes"],
                      failures=int(saved.get("failures") or 0),
                      last_approval=saved["last_approval"], verified_at=saved["verified_at"])


def current(memory, fix):
    if fix.get("workspace") != workspace(memory):
        return False
    if fix["teaching"] and fix.get("generation") != _epoch(memory):
        return False
    saved = _lookup(memory, fix["scope"])
    if saved is None:
        return fix["teaching"] and not fix["revision"]
    return saved["revision"] == fix["revision"] and bool(saved["enabled"]) != fix["teaching"]


def read_report(memory, name):
    """Return validated local Markdown bytes and file metadata, or None if absent."""
    if (not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_-]{0,31}\.[mM][dD]", name)
            or name.rsplit(".", 1)[0].lower() in _RESERVED_NAMES
            or str(memory.db_path) == ":memory:"):
        raise ValueError("Choose a Markdown file in a saved workspace.")
    root = memory.db_path.parent.resolve()
    folder = root / "reports"
    path = folder / name
    if (folder.is_symlink() or path.is_symlink() or path.resolve().parent != folder
            or getattr(folder, "is_junction", lambda: False)()):
        raise ValueError("Use a local report without links.")
    try:
        original = path.lstat()
    except FileNotFoundError:
        return None
    if not path.is_file() or original.st_nlink != 1:
        raise ValueError("Use a regular, unlinked report file.")
    with path.open("rb") as stream:
        opened = os.fstat(stream.fileno())
        if not os.path.samestat(original, opened) or opened.st_nlink != 1:
            raise ValueError("The report changed while opening it.")
        content = stream.read(1_048_577)
        final = path.lstat()
        if (not os.path.samestat(opened, final) or final.st_nlink != 1
                or opened.st_mtime_ns != final.st_mtime_ns or final.st_size != len(content)):
            raise ValueError("The report changed while reading it or exceeds the verification limit.")
    if len(content)>1_048_576:
        raise ValueError("The report exceeds the verification limit.")
    lines = content.decode("utf-8-sig").strip().splitlines()
    if not lines or not lines[0].startswith("# ") or not any(s.strip() for s in lines[1:]):
        raise ValueError("Expected a Markdown heading and report content.")
    return content, final


def report_state(memory, name):
    """Never persist the report or its hash."""
    report = read_report(memory, name)
    return hashlib.sha256(report[0]).digest() if report else None


def record(memory, aid):
    """Called in the same transaction as the single executing -> done transition."""
    row = memory.conn.execute(
        "SELECT a.payload,p.step FROM approvals a JOIN desktop_progress p ON p.approval_id=a.id "
        "WHERE a.id=? AND a.kind='desktop_sequence' AND a.status='done' AND p.state='verified'",
        (aid,)).fetchone()
    if not row:
        return
    payload = json.loads(row[0])
    fix = payload.get("procedure")
    if not fix or row[1] != len(payload["steps"]) or not current(memory, fix):
        return
    if not fix["teaching"]:
        memory.conn.execute("UPDATE desktop_procedures SET successes=successes+1,last_approval=?,verified_at=? "
                            "WHERE scope=? AND revision=? AND enabled=1",
                            (aid, time.time(), fix["scope"], fix["revision"]))
        return
    _ensure_failures_col(memory.conn)
    memory.conn.execute(
        "INSERT INTO desktop_procedures(scope,workspace,app_version,revision,enabled,prior_label,"
        "failed_button,steps,report,last_approval,verified_at,successes,failures,task_type) "
        "VALUES(?,?,?,?,1,?,?,?,?,?,?,1,0,?) "
        "ON CONFLICT(scope) DO UPDATE SET revision=excluded.revision,enabled=1,steps=excluded.steps,"
        "report=excluded.report,last_approval=excluded.last_approval,verified_at=excluded.verified_at,"
        "successes=1,failures=0,task_type=excluded.task_type",
        (fix["scope"], workspace(memory), _app(payload["identity"]), secrets.token_hex(16),
         payload["previous"], fix["failed"], json.dumps(payload["steps"]), fix["report"], aid, time.time(),
         _TASK_TYPE))


def management(line):
    return re.fullmatch(r"(?:(?:show|list)(?: my)? learned fixes|(disable|enable|forget) learned fix #?(\d{1,12}))",
                        " ".join(line.split()).strip(" .!?"), re.I)


def confidence(successes: int, failures: int) -> float:
    """Laplace-smoothed reliability score in [0.0, 1.0] favoring more verified wins."""
    s = successes if type(successes) is int and successes >= 0 else 0
    f = failures if type(failures) is int and failures >= 0 else 0
    return round((s + 1) / (s + f + 2), 4)


def _list_records_locked(memory) -> list[dict]:
    key = workspace(memory)
    items: list[dict] = []
    for row in memory.conn.execute("SELECT * FROM desktop_procedures WHERE workspace=? ORDER BY id", (key,)):
        task_type = row["task_type"] if "task_type" in row.keys() else _TASK_TYPE
        succ = int(row["successes"])
        fail = int(row["failures"]) if "failures" in row.keys() else 0
        items.append({
            "id": int(row["id"]),
            "task_type": task_type,
            "app_version": str(row["app_version"])[:8],
            "enabled": bool(row["enabled"]),
            "successes": succ,
            "failures": fail,
            "confidence": confidence(succ, fail),
            "verified_at": float(row["verified_at"]),
            "last_approval": int(row["last_approval"]),
            "prior_label": str(row["prior_label"]),
            "failed_button": str(row["failed_button"]),
            "steps": json.loads(row["steps"]),
            "report": str(row["report"] or ""),
        })
    return items


def match_candidates(memory, *, app_version: str = "", prior_label: str = "", failed_button: str = "") -> list[dict]:
    """Read-only enabled fixes in the current workspace ranked by Laplace confidence."""
    ver_prefix = str(app_version or "").strip()[:8].casefold()
    prior_cf = str(prior_label or "").strip().casefold()
    btn_cf = str(failed_button or "").strip().casefold()
    rows = [
        r for r in list_records(memory)
        if r["enabled"]
        and (not ver_prefix or r["app_version"].casefold() == ver_prefix)
        and (not prior_cf or r["prior_label"].strip().casefold() == prior_cf)
        and (not btn_cf or r["failed_button"].strip().casefold() == btn_cf)
    ]
    rows.sort(key=lambda r: (-r["confidence"], -r["successes"], r["id"]))
    return rows


def export_sanitized(memory) -> list[dict]:
    """Export reusable control signatures without scopes, approvals, workspaces, or secrets."""
    out: list[dict] = []
    for r in list_records(memory):
        out.append({
            "task_type": r["task_type"],
            "app_version": r["app_version"],
            "enabled": r["enabled"],
            "successes": r["successes"],
            "failures": r["failures"],
            "confidence": r["confidence"],
            "prior_label": mask_secrets(r["prior_label"]),
            "failed_button": mask_secrets(r["failed_button"]),
            "steps": [[mask_secrets(str(b)), mask_secrets(str(s))] for b, s in r["steps"]],
        })
    return out


def export_file(memory):
    """Write a new local, data-only snapshot. No caller-supplied path or overwrite."""
    if str(memory.db_path) == ":memory:":
        raise ValueError("Open a saved workspace before exporting.")
    try:
        rows = export_sanitized(memory)
        if not rows:
            raise ValueError("No learned fixes in this workspace. No file written.")
        data = (json.dumps(rows, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf8")
    except (TypeError, KeyError, IndexError, json.JSONDecodeError) as exc:
        raise ValueError("A learned fix could not be read. Check the saved fixes.") from exc
    root = memory.db_path.parent.resolve(strict=True)
    folder = root / "exports"
    folder.mkdir(exist_ok=True, mode=0o700)
    if (folder.is_symlink() or getattr(folder, "is_junction", lambda: False)()
            or folder.resolve(strict=True) != folder):
        raise ValueError("Use a local exports folder without links.")
    target = folder / ("learned-fixes-" + secrets.token_hex(8) + ".json")
    tmp = tempfile.NamedTemporaryFile(dir=folder, delete=False)
    try:
        with tmp as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
            original = os.fstat(out.fileno())
        # Publish only complete bytes. A collision must never replace another file.
        os.link(tmp.name, target)
        with target.open("rb") as saved:
            if (not os.path.samestat(os.fstat(saved.fileno()), original)
                    or saved.read(len(data)+1) != data or not os.path.samestat(target.lstat(), original)):
                raise OSError("Verification failed")
    finally:
        os.unlink(tmp.name)
    return {"count": len(rows), "path": str(target)}


def list_records(memory) -> list[dict]:
    """Return workspace-scoped learned fixes with opaque version tags."""
    with memory._lock:
        return _list_records_locked(memory)


def mutate_record(memory, action: str, item_id: int) -> tuple[bool, list[dict]]:
    """Enable, disable, or forget a learned fix inside the current workspace."""
    if action not in ("enable", "disable", "forget"):
        raise ValueError("Unknown procedure action.")
    if type(item_id) is not int or not 0 < item_id < 2**63:
        raise ValueError("Choose a valid learned fix number.")
    key = workspace(memory)
    with memory._lock, memory.conn:
        if action == "forget":
            changed = memory.conn.execute(
                "DELETE FROM desktop_procedures WHERE workspace=? AND id=?", (key, item_id)
            )
            if changed.rowcount:
                invalidate_pending(memory)
        else:
            _ensure_failures_col(memory.conn)
            changed = memory.conn.execute(
                "UPDATE desktop_procedures SET enabled=?,revision=?,failures=CASE WHEN ?=1 THEN 0 ELSE failures END "
                "WHERE workspace=? AND id=?",
                (int(action == "enable"), secrets.token_hex(16), int(action == "enable"), key, item_id),
            )
        return bool(changed.rowcount), _list_records_locked(memory)


def manage(memory, line):
    match = management(line)
    if not match:
        return None
    def answer(message, status="done"):
        return result(message, status, operation="desktop.fixes", spoken="Check the private details on screen.")
    key = workspace(memory)
    with memory._lock:
        if not match[1]:
            lines = []
            for row in memory.conn.execute("SELECT * FROM desktop_procedures WHERE workspace=? ORDER BY id", (key,)):
                steps = " → ".join(f"{b} ({s})" for b,s in json.loads(row["steps"]))
                proof = (" + changed " + row["report"]) if row["report"] else ""
                when = datetime.fromtimestamp(row["verified_at"]).strftime("%Y-%m-%d %H:%M")
                task_type = row["task_type"] if "task_type" in row.keys() else _TASK_TYPE
                lines.append(f"#{row['id']} · {task_type} · v:{row['app_version'][:8]} · "
                             f"{'enabled' if row['enabled'] else 'disabled'} · "
                             f"{row['successes']} verified · {when} · approval #{row['last_approval']}\n"
                             f"After {row['prior_label']}, if {row['failed_button']} is unavailable: {steps}{proof}")
            return answer("\n\n".join(lines) or "No verified fixes in this workspace.")
        action, number = match[1].lower(), int(match[2])
        with memory.conn:
            if action == "forget":
                changed = memory.conn.execute("DELETE FROM desktop_procedures WHERE workspace=? AND id=?", (key,number))
                if changed.rowcount:
                    invalidate_pending(memory)
            else:
                _ensure_failures_col(memory.conn)
                changed = memory.conn.execute(
                    "UPDATE desktop_procedures SET enabled=?,revision=?,failures=CASE WHEN ?=1 THEN 0 ELSE failures END "
                    "WHERE workspace=? AND id=?",
                    (int(action=="enable"), secrets.token_hex(16), int(action=="enable"), key, number))
    if not changed.rowcount:
        return answer("No matching fix in this workspace.", "clarify")
    return answer(f"Fix #{number} " + {"disable":"disabled", "enable":"enabled", "forget":"forgotten"}[action]+".")
