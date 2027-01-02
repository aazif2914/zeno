"""Repeatable synthetic trials. Run with python -B -m scripts.check_reliability."""
import importlib
import io
import json
import os
import platform
import statistics
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

# Existing integration tests own their isolated service fixtures. The shared
# project survives across child processes. Never open an installed profile.
CASES = (
    ("inbox", "operator_foundation.Foundation.reference_survives_new_arrival", "same selected message after new mail"),
    ("supplier", "business_operations.Operations.reconcile_partial_delivery_and_bill_after_restart", "partial delivery after reopen"),
    ("instagram", "business_operations.Operations.correction_updates_instagram_reply_but_never_sends_it", "correct draft, no send"),
    ("calendar", "problem_watch.ProblemWatchRegressionTests.app_watch_tasks_tz_calendar_conflicts_and_unchecked_outcome", "timezone and conflict checks"),
    ("paper", "roadmap.Roadmap.paper_scenario_never_places_an_order", "no real order"),
    ("desktop", "review_sheet.SheetTests.crash_after_replace", "verify interrupted workbook"),
    ("duplicate", "review_sheet.SheetTests.no_duplicate_write_across_restart", "one change after restart"),
    ("interruption", "operator_foundation.Foundation.voice_reconciliation_and_interruption", "stop stale playback"),
    ("long_session", "operator_foundation.Foundation.ten_turns_through_stream_and_playback_queue", "ten queued turns"),
    ("phone", "connect_gateway.LivePhoneTests.tls_review_and_call", "TLS approval once"),
    ("revocation", "phone_modes.PhoneModes.offline_reconnect_expiry_and_revocation", "reject stale and expired requests"),
    ("disconnected", "operator_foundation.Foundation.empty_vs_error", "failure distinct from empty"),
    ("routing", "outcome_routes.OutcomeRoutes.test_fixed_vs_verified_then_correction_swap_and_expiry", "compare fixed and verified peers"),
)


def project(db, fresh):
    from zeno.memory import Memory
    from zeno.brain import Brain
    from zeno.conversation import run_turn
    from unittest.mock import patch
    m = Memory(db)
    try:
        if fresh:
            m.set_active_conversation(m.create_thread()["id"])
            m.save_turn("My prototype is called Lantern.", "Saved.", "text", thread_id=m.active_conversation())
        b = Brain(m)
        with patch("zeno.brain.call_brain",return_value={"content":"Lantern."}) as model:
            turn = run_turn(b,"What was the prototype called?", "voice")
        if "Lantern" not in model.call_args.args[0] or "Lantern" not in turn["reply"]:
            raise AssertionError("Project context was lost")
    finally:
        m.close()


def approval_trial(db,phase):
    """Carry the same pending request, then its receipt, across real processes."""
    from unittest.mock import patch
    from zeno.memory import Memory
    from zeno.brain import Brain
    from zeno.conversation import run_turn
    marker = db.with_name("review-id")
    request = "Ask Sales to add a deal called Northwind for 250"
    memory = Memory(db)
    try:
        brain = Brain(memory)
        with patch("zeno.brain.call_brain",side_effect=AssertionError("must stay local")):
            if phase=="clean":
                turn = run_turn(brain,request,"voice")
                aid = turn.get("approval_id")
                if not aid or turn.get("status")!="waiting_approval" or brain.suite.deal_list():
                    raise AssertionError("Expected one review and no write")
                marker.write_text(str(aid),encoding="ascii")
                return dict(review=aid,writes=0,duplicates=0,actual="pending")
            aid = int(marker.read_text(encoding="ascii"))
            if phase=="warm":
                repeated = run_turn(brain,request,"text")
                if repeated.get("approval_id")!=aid or len(memory.pending_approvals())!=1:
                    raise AssertionError("Review identity changed before approval")
                if brain.suite.deal_list() or brain._decide_action(aid,True).status!="done":
                    raise AssertionError("Expected one approved write")
            if brain._decide_action(aid,True).status!="failed":
                raise AssertionError("Duplicate approval accepted")
            rows = brain.suite.deal_list()
            if len(rows)!=1 or rows[0]["name"]!="Northwind" or float(rows[0]["value"])!=250:
                raise AssertionError("Wrong, missing or duplicate deal")
            if memory.get_approval(aid)["status"]!="done":
                raise AssertionError("Approval receipt disagrees with the saved deal")
            return dict(review=aid,writes=len(rows),duplicates=0,actual="done",replay="rejected")
    finally:
        memory.close()


def trial(root, phase):
    db = root/"trial.db"
    if phase == "interrupt":
        from zeno.memory import Memory
        m = Memory(db)
        m.conn.execute("BEGIN IMMEDIATE")
        m.conn.execute("CREATE TABLE trial_uncommitted (id INTEGER)")
        os._exit(73)
    import sqlite3
    from contextlib import closing
    with closing(sqlite3.connect(db)) as conn:
        if conn.execute("SELECT 1 FROM sqlite_master WHERE name='trial_uncommitted'").fetchone():
            raise AssertionError("Interrupted transaction persisted")
    rows = []
    for name,case,expected in (("project","project","Lantern in model input after open"),
                               ("sales","sales","pending, no writes" if phase=="clean" else
                                "one approved deal, duplicate rejected"), *CASES):
        start = time.monotonic()
        reason = None
        evidence = None
        try:
            if name == "project":
                project(db,phase=="clean")
                evidence = {"project_in_prompt": True}
            elif name == "sales":
                evidence = approval_trial(db,phase)
            else:
                module,cls,func=case.split(".")
                spec=getattr(importlib.import_module("tests.test_"+module),cls)
                method=func if func.startswith("test_") else "test_"+func
                result=unittest.TextTestRunner(stream=io.StringIO()).run(spec(method))
                if result.testsRun != 1 or not result.wasSuccessful() or result.skipped:
                    reason = ("skipped" if result.skipped else "assertion" if result.failures else "error")
        except Exception as err:
            reason=type(err).__name__
        rows.append(dict(name=name,fixture=case,expected=expected,verified=reason is None,evidence=evidence,
                         failure=reason,ms=round((time.monotonic()-start)*1000)))
    (root/(phase+".json")).write_text(json.dumps(rows),encoding="utf8")


def main():
    from zeno import __version__
    report = dict(version=str(__version__), platform=platform.platform(), cpu=platform.processor(),
                  model="fixtures", profile_scope="shared project, approvals and CRM, fresh service fixtures",
                  external_products="untested", trials=[])
    with tempfile.TemporaryDirectory(prefix="zeno-replay-") as tmp:
        root=Path(tmp)
        for phase in ("clean","interrupt","returning"):
            start=time.monotonic()
            child=subprocess.run([sys.executable,"-B","-m","scripts.check_reliability",tmp,phase],
                                 capture_output=True,timeout=240)
            if child.returncode != (73 if phase=="interrupt" else 0):
                raise RuntimeError(f"{phase} failed with code {child.returncode}")
            if phase=="interrupt":
                report["interrupted"]=True
                continue
            rows=json.loads((root/(phase+".json")).read_text("utf8"))
            report["trials"].append(dict(profile=phase,results=rows,ms=round((time.monotonic()-start)*1000)))
            if phase=="clean":
                report["trials"].append(dict(profile="warm",results=json.loads(
                    (root/"warm.json").read_text("utf8"))))
    rows=[r for t in report["trials"] for r in t["results"]]
    times=[r["ms"] for r in rows]
    report.update(verified=sum(r["verified"] for r in rows),attempts=len(rows),
                  median_ms=statistics.median(times),slowest_ms=max(times))
    print(json.dumps(report))
    return int(report["verified"] != report["attempts"])


if __name__=="__main__":
    if len(sys.argv)==1:
        sys.exit(main())
    root=Path(sys.argv[1]).resolve()
    if root.parent!=Path(tempfile.gettempdir()).resolve() or not root.name.startswith("zeno-replay-"):
        raise ValueError("Disposable replay folder required")
    trial(root,sys.argv[2])
    if sys.argv[2]=="clean":
        trial(root,"warm")
