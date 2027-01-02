"""One reviewed Windows export contract. No inferred buttons or arbitrary paths."""
from datetime import datetime
import json
import re
import time

from . import procedures
from .actions import ActionResult
from .mail_conversation import result
from .private_text import mask_secrets

WINDOW = "Local Exporter"
NAME = "report.md"
LAYOUTS = {
    "Exporter-1": (("Check service", "Exporter stopped"), ("Refresh descriptor", "Refreshed"),
                   ("Resume", "Serving"), ("Check status", "Report ready")),
    "Exporter-2": (("Export report", "Report ready"),),
}
_JOB = r"[A-Za-z0-9][A-Za-z0-9 _.-]{0,63}"


def requested(line):
    return bool(re.fullmatch(
        r"(?:(?:can|could|would) you )?(?:please )?export (?:the |my |this )?(?:current )?report"
        r"(?: (?:in|from) local exporter)?(?:,? (?:and )?tell me where (?:it was saved|you saved it|it is))?[.!?]*",
        line.strip(), re.I))


def _path(memory):
    return memory.db_path.parent.resolve() / "reports" / NAME


def _folder_id(path):
    folder = path.parent
    if not folder.is_dir() or folder.resolve() != folder or folder.is_symlink() or getattr(folder, "is_junction", lambda: False)():
        raise ValueError("Invalid reports folder.")
    info = folder.stat()
    return [info.st_dev, info.st_ino]


def _valid_job(job):
    return (isinstance(job, str) and re.fullmatch(_JOB, job)
            and job == job.strip() and mask_secrets(job) == job)


def _current(memory):
    report = procedures.read_report(memory, NAME)
    if not report:
        return None, None
    content, stat = report
    lines = content.decode("utf-8-sig").splitlines()
    if len(lines) != 2 or lines[0] != "# Local report" or not _valid_job(lines[1]):
        raise ValueError("Unexpected report format.")
    return lines[1], [stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns]


def request(brain):
    from .desktop_tasks import _step, DirectExportLayout
    memory = brain.memory
    path = _path(memory)
    try:
        folder = _folder_id(path)
        old, stamp = _current(memory)
    except (OSError, ValueError):
        return result(f"Check {path}. I need a local reports folder and won't replace an unrelated file.",
                      "clarify", operation="desktop.export")
    try:
        def inspect(version):
            return _step(WINDOW, *LAYOUTS[version][0], export=dict(path=str(path), version=version))
        version = "Exporter-1"
        try:
            identity, rid, job = inspect(version)
        except DirectExportLayout:
            version = "Exporter-2"
            identity, rid, job = inspect(version)
        if not _valid_job(job):
            raise ValueError("Invalid job.")
    except (OSError, ValueError, RuntimeError):
        return result(f"Open one visible Local Exporter (Exporter-1 or Exporter-2) with a job and destination {path}. "
                      "I couldn't confirm that setup. No controls pressed.",
                      "clarify", operation="desktop.export")
    if old == job:
        return result(f"{path} already contains job {job}. I haven't exported a new file. "
                      "Move the old copy aside before exporting this job again.",
                      "clarify", operation="desktop.export")
    action = f"Replace existing report for {old}" if stamp else "Create report"
    steps = LAYOUTS[version]
    detail = "\n".join([
        f"Windows · {WINDOW} ({version}) · Job {job}", f"{action} · {path}",
        *(f"{i}. Press “{button}” and verify “{label}”" for i, (button, label) in enumerate(steps, 1)),
        ("Refresh descriptor changes the export target. Resume writes the report."
         if version == "Exporter-1" else "Export report writes the file directly."),
        "I'll reopen the Markdown file and check for a new report with this exact job ID.",
        "Approve within two minutes, then bring Local Exporter to the front within five seconds."])
    pending = brain._request_approval("desktop_sequence", detail, dict(
        window=WINDOW, steps=steps, identity=identity, rid=rid, workspace=procedures.workspace(memory),
        expires=time.time()+120, export=dict(job=job, path=str(path), before=stamp, previous_job=old,
                                            version=version, folder=folder)))
    response = result(detail+"\n"+pending, pending.status, operation="desktop.export",
                      spoken="Review the export in Inbox. I haven't pressed anything.")
    response.approval_id = pending.approval_id
    return response


def valid(memory, data, aid):
    spec = data["export"]
    row = memory.get_approval(aid) if aid else None
    return (row and row["kind"] == "desktop_sequence" and row["status"] == "executing"
            and json.loads(row["payload"]) == data
            and isinstance(spec, dict) and set(spec) == {"job", "path", "before", "previous_job", "version", "folder"}
            and _valid_job(spec["job"]) and spec["path"] == str(_path(memory))
            and isinstance(spec["version"], str) and spec["version"] in LAYOUTS
            and data["window"] == WINDOW and data["steps"] == [list(pair) for pair in LAYOUTS[spec["version"]]]
            and not data.keys() & {"parent", "procedure", "lesson", "previous", "account"})


def unchanged(memory, spec):
    try:
        if _folder_id(_path(memory)) != spec["folder"]:
            return False
        old, stamp = _current(memory)
        return old == spec["previous_job"] and old != spec["job"] and stamp == spec["before"]
    except (OSError, ValueError):
        return False


def interruption_receipt(plan, index, *, reason="", verified_at=None):
    data = plan if isinstance(plan, dict) else {}
    spec = data.get("export") if isinstance(data.get("export"), dict) else {}
    raw_steps = data.get("steps")
    steps = list(raw_steps) if isinstance(raw_steps, (list, tuple)) else []
    total = len(steps)
    done_n = max(0, min(index, total)) if type(index) is int else 0
    job = mask_secrets(str(spec.get("job") or "unknown"))
    path = mask_secrets(str(spec.get("path") or "unknown"))
    def _pair(entry):
        return (
            isinstance(entry, (list, tuple)) and len(entry) == 2
            and isinstance(entry[0], str) and isinstance(entry[1], str)
        )
    last_entry = steps[done_n - 1] if done_n else None
    last = f"“{mask_secrets(last_entry[1])}”" if _pair(last_entry) else ("unknown" if done_n else "none")
    rem_parts = [mask_secrets(p[0]) for p in steps[done_n:] if _pair(p)]
    if rem_parts:
        remaining = ", ".join(rem_parts) + f"; reopen and verify {path}"
    elif done_n < total:
        remaining = f"Inspect remaining step(s); reopen and verify {path}"
    else:
        remaining = f"Reopen and verify {path}"
    raw_when = verified_at.strip() if isinstance(verified_at, str) else ""
    when = mask_secrets(raw_when) if raw_when else "not verified"
    clean_reason = mask_secrets(str(reason or "")).strip()
    if clean_reason and clean_reason[-1] not in ".!?":
        clean_reason += "."
    lead = f"{clean_reason} " if clean_reason else ""
    return "\n".join([
        f"Interrupted export for {job} · {done_n}/{total} verified.",
        f"Last verified: {last}.",
        f"Remaining: {remaining}.",
        f"Expected file: {path}.",
        f"Verification time: {when}.",
        f"Manual inspection needed: {lead}Check {path} and the Local Exporter window before starting a fresh review. "
        "File existence alone does not verify completion. Do not replay.",
    ])


def receipt(memory, spec, aid):
    count = len(LAYOUTS[spec["version"]])
    try:
        job, stamp = _current(memory)
        if job != spec["job"] or stamp == spec["before"] or _folder_id(_path(memory)) != spec["folder"]:
            raise ValueError("No fresh, matching report.")
    except (OSError, ValueError):
        memory.desktop_checkpoint(aid, count, "unverified")
        plan = dict(export=spec, steps=[list(pair) for pair in LAYOUTS[spec["version"]]])
        return ActionResult(
            interruption_receipt(
                plan, count,
                reason=f"Local Exporter showed “Report ready”, but I couldn't verify a fresh report for {spec['job']}.",
            ),
            "partial",
        )
    when = datetime.now().astimezone().isoformat(timespec="seconds")
    return ActionResult(f"Exported {job} to {spec['path']}\nVerified {count}/{count} · "
                        f"Report ready · Reopened and matched the job at {when}.", "done")
