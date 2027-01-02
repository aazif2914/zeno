"""One reviewed numeric discrepancy in a dedicated, plain workspace workbook."""
from contextlib import contextmanager
from datetime import date, timedelta
from decimal import Decimal
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time
from zipfile import ZipFile

from . import invoice_compare
from .actions import ActionResult
from .mail_conversation import result
from .mail_reader import MailError
from .private_text import mask_secrets

KIND = "invoice_sheet"
NAME = "Invoice review.xlsx"
HEADER = ("Invoice", "PO", "Supplier", "SKU", "Currency", "Difference")
MAX_FILE = 2 * 1024 * 1024
TTL = 600
_COMMAND = re.compile(
    r"(?:propose (?:recording|adding)|record|add) (?:the )?(?:(imap|workspace) )?"
    r"invoice discrepancy for ([a-z0-9][a-z0-9./_-]{0,63}) (?:in|to) (?:the )?review sheet", re.I)
_INVALID = "Use a plain six-column workbook. Ask “Help with review sheet” for the format."
_UNCERTAIN = ("The saved file could not be verified. Inspect the workbook and any .zeno-review-*.original "
              "backup in its folder. Automatic retry is blocked.")


class ReviewError(Exception):
    """Only fixed user-safe messages."""


def requested(text):
    from .app_conversation import normalize
    line = normalize(text).casefold()
    return (line == "check review sheet" or
            ("review sheet" in line and "discrepancy" in line and "invoice" in line))


def _path(memory):
    if str(memory.db_path) == ":memory:":
        raise ReviewError("Choose a saved workspace first.")
    return memory.db_path.parent.resolve() / NAME


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _stamp(*values):
    return _digest(json.dumps(values, default=str, sort_keys=True).encode())


def _read(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
        raise ReviewError("I need the original Invoice review.xlsx in this workspace. Ask “Help with review sheet”.")
    with path.open("rb") as file:
        data = file.read(MAX_FILE + 1)
    if len(data) > MAX_FILE:
        raise ReviewError("The review workbook exceeds 2 MiB.")
    return data


def _load(raw):
    try:
        from openpyxl import load_workbook
    except ImportError:
        raise ReviewError("Excel support needs openpyxl. Install it before requesting a change.") from None
    with ZipFile(BytesIO(raw)) as archive:
        names = archive.namelist()
        if (len(names) > 32 or len(set(names)) != len(names)
                or sum(entry.file_size for entry in archive.infolist()) > 8 * MAX_FILE
                or any(not name.endswith((".xml", ".rels")) or name.startswith(
                    ("xl/externalLinks/", "xl/drawings/", "xl/tables/", "xl/charts/", "xl/comments"))
                    for name in names)):
            raise ReviewError(_INVALID)
    book = load_workbook(BytesIO(raw), keep_links=False)
    page = book.active
    if (book.sheetnames != ["Review"] or page.max_column != 6 or page.max_row > 5001
            or page.merged_cells.ranges or page.protection.sheet or page.sheet_state != "visible"
            or page.tables or page.conditional_formatting or page.data_validations.count
            or any(c.data_type in ("f", "e") or c.hyperlink or c.comment for row in page for c in row)
            or tuple(c.value for c in page[1]) != HEADER):
        book.close()
        raise ReviewError(_INVALID)
    return book


def _row(book, ref):
    rows = [(i, row) for i, row in enumerate(book.active.values, 1)
            if i > 1 and str(row[0]).strip().casefold() == ref.casefold()]
    if len(rows) != 1:
        raise ReviewError("I need exactly one row for that invoice. Check missing or duplicate references.")
    number, values = rows[0]
    if values[5] is not None:
        raise ReviewError("The difference cell is already filled. I won't overwrite it.")
    if book.active.row_dimensions[number].hidden or not all(
            isinstance(v, str) and v.strip() == v and v for v in values[:5]):
        raise ReviewError(_INVALID)
    return number, values


def _proposal(memory, raw, ref, source, day):
    book = _load(raw)
    try:
        number, (invoice, po, supplier, sku, currency, _) = _row(book, ref)
    finally:
        book.close()
    batch = invoice_compare.find_supplier(supplier, day, source)
    index = next((i for i, (_, code) in enumerate(batch.matches)
                  if code.casefold() == invoice.casefold()), None)
    if index is None:
        raise ReviewError("The invoice reference did not match yesterday’s supplier mail.")
    proof = invoice_compare.verified(memory, batch, index)
    if (invoice, po, sku, currency) != (proof.ref, proof.po, proof.sku, proof.currency):
        raise ReviewError("The invoice, PO, SKU or currency does not match the review row.")
    difference = proof.total - proof.expected
    if not difference or Decimal(str(float(difference))) != difference or abs(difference) >= 10**13:
        raise ReviewError("There is no nonzero amount I can record accurately in this sheet.")
    uid = batch.matches[index][0]
    # No account addresses, raw messages or tokens in the approval payload.
    return dict(before=_digest(raw), ref=invoice, po=po, source=batch.source, day=day.isoformat(),
                row=number, amount=str(difference), currency=currency,
                order=_stamp(proof.order_snapshot),
                target=_stamp(supplier.casefold(), invoice.casefold(), po),
                evidence=_stamp(batch.identity, uid, vars(proof)))


def _detail(data):
    return (f"{NAME} · Review!F{data['row']} · blank → {data['currency']} {Decimal(data['amount']):,.2f}\n"
            f"{data['source'].upper()} {data['day']} · {data['ref']} minus local {data['po']}. "
            "Only this cell’s value will change. Use a plain workbook. Approval lasts 10 minutes from creation.")


def _prior(memory, target):
    with memory._lock:
        row = memory.conn.execute(
            "SELECT a.status FROM sheet_writes w JOIN approvals a ON a.id=w.approval_id "
            "WHERE w.target=? AND a.status IN ('executing','done','partial') LIMIT 1", (target,)
        ).fetchone()
    if row:
        raise ReviewError("A prior write exists for that invoice. Check the review sheet and its receipt first.")


def request(brain, text, *, attachments=False):
    from .app_conversation import normalize
    from .turn_lifecycle import model_wait, TurnCancelled
    memory = brain.memory
    line = normalize(text)
    try:
        if line.lower() == "check review sheet":
            return latest(memory)
        hit = _COMMAND.fullmatch(line)
        if not hit or attachments or mask_secrets(line) != line:
            raise ReviewError("Use one invoice reference and no attachments. Ask “Help with review sheet”.")
        with model_wait():
            data = _proposal(memory, _read(_path(memory)), hit[2], hit[1], date.today()-timedelta(days=1))
        _prior(memory, data["target"])
        data["expires"] = time.time() + TTL
        detail = _detail(data)
        approval = brain._request_approval(KIND, detail, data)
        answer = result(f"{detail}\n{approval}", approval.status, operation="sheet.propose",
                        spoken="I’ve prepared the change. Check the amount and approve it in Inbox.")
        answer.approval_id = approval.approval_id
        return answer
    except TurnCancelled:
        raise
    except (MailError, ReviewError) as exc:
        message = str(exc)
    except Exception:
        message = "I couldn't verify the workbook or the invoice. Check the format, file access and mail connection."
    return result(message, "failed", operation="sheet.propose")


def _verify(raw, expected, data):
    if _digest(raw) != expected:
        raise ReviewError(_UNCERTAIN)
    book = _load(raw)
    try:
        page, n = book.active, data["row"]
        if (page.cell(n,1).value != data["ref"] or page.cell(n,2).value != data["po"]
                or page.cell(n,6).data_type != "n"
                or Decimal(str(page.cell(n,6).value)) != Decimal(data["amount"])):
            raise ReviewError(_UNCERTAIN)
    finally:
        book.close()


def _stage(raw, data):
    book = _load(raw)
    try:
        n = data["row"]
        book.active.cell(n,6).value = float(data["amount"])
        expected_rows = list(book.active.values)
        output = BytesIO()
        book.save(output)
    finally:
        book.close()
    staged = output.getvalue()
    check = _load(staged)
    try:
        if list(check.active.values) != expected_rows or len(staged) > MAX_FILE:
            raise ReviewError("The prepared sheet changed other data or exceeded the limit.")
    finally:
        check.close()
    _verify(staged, _digest(staged), data)
    return staged


@contextmanager
def _exclusive(memory):
    """A process crash releases the advisory lock, including on Windows."""
    path = _path(memory).with_suffix(".lock")
    if path.is_symlink():
        raise ReviewError("Check the review workspace.")
    with path.open("a+b") as lock:
        lock.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def decide(brain, row):
    memory, aid = brain.memory, row["id"]
    try:
        with _exclusive(memory):
            if not memory.decide(aid, True, expected=row):
                return ActionResult("No matching pending sheet approval.", "failed", aid)
            return brain._execute_approved(aid)
    except (OSError, ReviewError):
        return ActionResult("Check workbook access or wait for the other review to finish.", "failed", aid)


def _valid(memory, data):
    if memory.automation_paused() or not time.time() < data["expires"] <= time.time()+TTL+1:
        raise ReviewError("This request expired or automation is paused. Ask for a fresh review.")


def _identity(path):
    stat = path.lstat()
    return f"{stat.st_dev}/{stat.st_ino}"


def _move_new(src, dst):
    """Never replace a file another editor just saved."""
    if os.name == "nt":
        os.rename(src, dst)  # Windows rejects an existing destination.
        return
    if sys.platform.startswith("linux"):
        import ctypes
        rename = getattr(ctypes.CDLL(None, use_errno=True), "renameat2", None)
        if rename is not None:
            # Linux AT_FDCWD and RENAME_NOREPLACE. No link/unlink emulation.
            if rename(-100, os.fsencode(src), -100, os.fsencode(dst), 1):
                err = ctypes.get_errno()
                raise OSError(err, os.strerror(err))
            return
    raise ReviewError("This platform lacks a supported no-overwrite rename.")


def _publish(path, temp, before, expected):
    # Capture the actual destination, not just the bytes seen at preflight.
    # Both names are recoverable from the durable journal before moving it.
    original = temp.with_suffix(".original")
    _move_new(path, original)
    if _digest(_read(original)) != before or _digest(_read(temp)) != expected:
        raise ReviewError("The workbook changed at save time.")
    _move_new(temp, path)


def execute(memory, row, data):
    """Called only after the existing approval claim, under the workspace lock."""
    temp = stage_id = None
    prepared = False
    try:
        _valid(memory, data)
        path = _path(memory)
        raw = _read(path)
        if _digest(raw) != data["before"] or _detail(data) != row["detail"]:
            raise ReviewError("The workbook or request changed. Ask for a fresh review.")
        _prior(memory, data["target"])
        fresh = _proposal(memory, raw, data["ref"], data["source"], date.fromisoformat(data["day"]))
        if fresh != {k:v for k,v in data.items() if k != "expires"}:
            raise ReviewError("The account, invoice or purchase order changed. Ask for a fresh review.")
        staged = _stage(raw, data)
        expected = _digest(staged)
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".zeno-review-", suffix=".tmp",
                                         delete=False) as stream:
            temp = Path(stream.name)
            stage_id = _identity(temp)
            # Record ownership before writing any private data or moving the original.
            with memory._lock, memory.conn:
                memory.conn.execute("INSERT INTO sheet_writes VALUES (?,?,?,?,?)",
                                    (row["id"], data["target"], expected, temp.name, stage_id))
            stream.write(staged)
            stream.flush()
            os.fsync(stream.fileno())
        with memory._lock:
            # Keep other Zeno connections from changing the order between
            # this last check and replacement. The journal is already durable.
            with memory.conn:
                memory.conn.execute("BEGIN IMMEDIATE")
                order = memory.conn.execute("SELECT * FROM supplier_orders WHERE code=?", (data["po"],)).fetchone()
                if not order or _stamp(tuple(order)) != data["order"]:
                    raise ReviewError("The purchase order changed while preparing the edit.")
                if _digest(_read(path)) != data["before"] or _identity(temp) != stage_id:
                    raise ReviewError("The workbook changed while preparing the edit.")
                _valid(memory, data)
                prepared = True
                _publish(path, temp, data["before"], expected)
            _verify(_read(path), expected, data)
            _discard_original(temp, data["before"])
        return ActionResult(f"Saved and verified Review!F{data['row']}.", "done")
    except Exception as exc:
        if prepared:
            return reconcile(memory, row, data)
        message = str(exc) if isinstance(exc, (MailError,ReviewError)) else "I couldn't prepare the workbook. Check the original and request a new review."
        return ActionResult(message, "failed")
    finally:
        if temp and stage_id:
            _discard_stage(temp, stage_id)


def _discard_stage(path, stage_id):
    """Also clean a partially written stage if it is still our original file."""
    try:
        if _identity(path) == stage_id and not path.is_symlink():
            path.unlink()
    except OSError:
        pass


def _discard_original(temp, before):
    original = temp.with_suffix(".original")
    if _digest(_read(original)) != before:
        raise ReviewError(_UNCERTAIN)
    original.unlink()


def reconcile(memory, row, data):
    """Restore an interrupted capture if needed. Never replay the approved edit."""
    with memory._lock:
        entry = memory.conn.execute("SELECT expected,staged_name,staged_id FROM sheet_writes WHERE approval_id=?", (row["id"],)).fetchone()
    if not entry:
        return ActionResult("Interrupted before saving. Request a new review.", "failed")
    temp = None
    try:
        path = _path(memory)
        expected, name, stage_id = entry
        if not re.fullmatch(r"\.zeno-review-[a-z0-9_]+\.tmp", name):
            raise ReviewError(_UNCERTAIN)
        temp = path.parent / name
        original = temp.with_suffix(".original")
        unconsumed = temp.exists() and _identity(temp) == stage_id
        if original.exists() and not path.exists() and not original.is_symlink():
            _move_new(original, path)
        raw = _read(path)
        if unconsumed:
            if original.exists():
                # Another editor recreated the destination. Preserve both versions.
                raise ReviewError(_UNCERTAIN)
            return ActionResult("The edit was not applied. Check the current file and request a fresh review.", "failed")
        if _identity(path) != stage_id:
            raise ReviewError(_UNCERTAIN)
        _verify(raw, expected, data)
        if original.exists():
            _discard_original(temp, data["before"])
        return ActionResult(f"Recovered and verified Review!F{data['row']} without repeating the edit.", "done")
    except Exception:
        return ActionResult(_UNCERTAIN, "partial")
    finally:
        if temp:
            _discard_stage(temp, stage_id)


def recover(memory):
    with memory._lock:
        active = memory.conn.execute(
            "SELECT 1 FROM approvals WHERE kind=? AND status IN ('executing','approved') LIMIT 1", (KIND,)
        ).fetchone()
    if not active:
        return
    try:
        with _exclusive(memory), memory._lock:
            rows = memory.conn.execute(
                "SELECT * FROM approvals WHERE kind=? AND status IN ('executing','approved')", (KIND,)
            ).fetchall()
            for row in rows:
                data = json.loads(row["payload"])
                outcome = reconcile(memory, row, data)
                if row["status"] == "approved":
                    memory.claim_approval(row["id"])
                memory.finish_approval(row["id"], outcome.status, outcome)
    except (OSError, ReviewError, ValueError):
        return  # Another process may still be working. Leave the durable claim intact.


def latest(memory):
    recover(memory)
    with memory._lock:
        row = memory.conn.execute(
            "SELECT a.id,a.status,r.output FROM approvals a LEFT JOIN approval_results r ON a.id=r.approval_id "
            "WHERE a.kind=? ORDER BY a.id DESC LIMIT 1", (KIND,)
        ).fetchone()
    if not row:
        return result("No spreadsheet proposals yet.", operation="sheet.status")
    return result(f"Review #{row[0]} · {row[1]} · {row[2] or 'Check Inbox.'}", operation="sheet.status",
                  spoken=f"The last spreadsheet request is {row[1]}. Details are on screen.")
