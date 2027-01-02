"""Offline Zeno regression benchmark. See docs/LOCAL_COMPARISON.md for product trials."""
from __future__ import annotations

import json
import os
from pathlib import Path
from statistics import median
import subprocess
import sys
import tempfile
import time
from typing import Any
import unittest

_ROOT = Path(__file__).resolve().parent.parent
if __package__ in (None, ""):
    sys.path.insert(0, str(_ROOT))
from scripts.benchmark_cases import CASES

_SECTIONS = (
    (1, 15, "desktop"),
    (16, 25, "learning"),
    (26, 35, "capability"),
    (36, 45, "routing"),
    (46, 65, "business"),
    (66, 75, "voice"),
    (76, 85, "phone"),
    (86, 90, "workspace"),
    (91, 100, "verification"),
)


def load_specs() -> list[dict[str, str]]:
    specs: list[dict[str, str]] = []
    for start, end, category in _SECTIONS:
        for num in range(start, end + 1):
            specs.append({
                "id": f"{num:03d}",
                "category": category,
                "status": "frozen",
                "scenario": CASES.get(f"{num:03d}") or _PROBES[f"{num:03d}"].__name__.removeprefix("_probe_"),
            })
    return specs


def _probe_export_receipt() -> bool:
    from zeno import report_export

    txt = report_export.interruption_receipt(
        {"export": {"job": "B1", "path": "reports/report.md"}, "steps": [["A", "S1"], ["B", "S2"]]},
        1,
    )
    return "1/2 verified." in txt and "Do not replay." in txt


def _probe_learning_demotion() -> bool:
    from zeno import procedures
    from zeno.memory import Memory

    with tempfile.TemporaryDirectory() as td:
        m = Memory(Path(td) / "b.db")
        try:
            ws = procedures.workspace(m)
            with m._lock, m.conn:
                m.conn.execute(
                    "INSERT INTO desktop_procedures(scope,workspace,app_version,revision,enabled,prior_label,"
                    "failed_button,steps,report,last_approval,verified_at,successes,task_type) "
                    "VALUES('s',?,'a', 'r',1,'p','f','[]','',1,1.0,1,'windows.buttons')",
                    (ws,),
                )
            fix = {"scope": "s", "workspace": ws, "revision": "r", "teaching": False}
            return (
                not procedures.record_failure(m, fix)["disabled"]
                and not procedures.record_failure(m, fix)["disabled"]
                and procedures.record_failure(m, fix)["disabled"]
            )
        finally:
            m.close()


def _probe_capability_gap() -> bool:
    from zeno import tool_builder

    return (
        not tool_builder.classify_gap("Gmail login expired")["propose_tool"]
        and tool_builder.classify_gap("I don't have a tool for tax split")["propose_tool"]
    )


def _probe_routing_summary() -> bool:
    from zeno.providers import outcomes

    with outcomes._lock:
        saved = list(outcomes._samples)
        try:
            outcomes.clear()
            outcomes.record("bench", "r1", "m1", "answered", 100, 30, identity=outcomes.signature("r1", "k", "m1"), verified=True, warm=True)
            return outcomes.summary_by_task()["bench"][0]["wins"] == 1
        finally:
            outcomes._samples.clear()
            outcomes._samples.extend(saved)


def _probe_invoice_math() -> bool:
    from zeno.invoice_multiline import InvoiceError, parse_invoice_text

    parsed = parse_invoice_text(
        "Invoice: I1\nSupplier: N\nPO: P1\nCurrency: USD\nItem: S1 | 2 | 12.50\nTax: 5.00\nTotal: 30.00\n"
    )
    try:
        parse_invoice_text("Invoice: I2\nSupplier: N\nPO: P1\nCurrency: USD\nItem: S1 | 2 | 12,50\n")
        return False
    except InvoiceError:
        return parsed["computed_total"] == "30.00"


def _probe_auto_policy() -> bool:
    from zeno import auto_policy
    from zeno.memory import Memory

    with tempfile.TemporaryDirectory() as td:
        m = Memory(Path(td) / "ap.db")
        try:
            if auto_policy.get_policy(m)["enabled"]:
                return False
            try:
                auto_policy.update_policy(m, enabled=True, actions=["refund"])
                return False
            except auto_policy.PolicyError:
                return True
        finally:
            m.close()


def _probe_workspace_preview() -> bool:
    from zeno import flowstate

    prev = flowstate.preview_snapshot(
        {"tabs": ["https://example.org/x?token=secret"], "apps": ["notepad"]},
        existing_tabs=["https://example.org/x"],
        running_apps=["notepad"],
    )
    return "secret" not in json.dumps(prev) and prev["already_open"] == 2


def _probe_evidence_reject() -> bool:
    from zeno import evidence_check

    return (
        not evidence_check.verify_claim({"claimed": "done"})["verified"]
        and not evidence_check.verify_claim({
            "claimed": "done",
            "evidence": {"children": [{"id": "c1", "status": "denied"}]},
        })["verified"]
    )


def _probe_desktop_pause_guard() -> bool:
    from unittest.mock import patch
    from zeno import desktop_tasks, procedures
    from zeno.memory import Memory

    with tempfile.TemporaryDirectory() as td:
        m = Memory(Path(td) / "dp.db")
        try:
            ws = procedures.workspace(m)
            ident = f"1/2/3/{'A'*64}/{'B'*64}"
            with m._lock, m.conn:
                m.conn.execute(
                    "INSERT INTO desktop_procedures(scope,workspace,app_version,revision,enabled,prior_label,"
                    "failed_button,steps,report,last_approval,verified_at,successes,task_type) "
                    "VALUES(?,?,?,?,1,?,?,?,?,?,?,1,'windows.buttons')",
                    ("b_sc", ws, "A" * 64, "b_rev", "Ready", "Export", json.dumps([["Refresh", "Done"]]), "", 1, 1800000000.0),
                )
            data = {
                "window": "Sample", "identity": ident, "rid": "r1", "workspace": ws,
                "steps": [["Refresh", "Done"]], "expires": time.time() + 100,
                "procedure": {"scope": "b_sc", "workspace": ws, "revision": "b_rev", "start": 0,
                              "failed": "Export", "report": "", "teaching": False},
            }
            with patch.object(desktop_tasks, "_step", side_effect=ValueError(desktop_tasks._FAILURE[18])):
                res = desktop_tasks.execute(m, data, aid=1)
            return res.status == "failed" and procedures.list_records(m)[0]["failures"] == 0
        finally:
            m.close()


def _probe_desktop_discover() -> bool:
    from unittest.mock import patch
    from zeno import desktop_access

    fake = {"ok": True, "pid": 1, "buttons": [{"name": "Run", "runtime_id": "1"}, {"name": "Run", "runtime_id": "2"}, {"name": "Save", "runtime_id": "3"}]}
    with patch.object(desktop_access, "buttons", return_value=fake):
        res = desktop_access.discover_controls(10, query="run")
    return res["ok"] and len(res["controls"]) == 2 and all(c["ambiguous"] for c in res["controls"]) and not desktop_access.discover_controls(0)["ok"]


def _probe_learning_confidence() -> bool:
    from zeno import procedures
    from zeno.memory import Memory

    with tempfile.TemporaryDirectory() as td:
        m = Memory(Path(td) / "lc.db")
        try:
            ws = procedures.workspace(m)
            with m._lock, m.conn:
                m.conn.execute(
                    "INSERT INTO desktop_procedures(scope,workspace,app_version,revision,enabled,prior_label,"
                    "failed_button,steps,report,last_approval,verified_at,successes,failures,task_type) "
                    "VALUES(?,?,?,?,1,?,?,?,?,?,?,6,0,'windows.buttons')",
                    ("hi", ws, "A" * 64, "r1", "Ready", "Export", json.dumps([["A", "B"]]), "", 9, 1800000000.0),
                )
                m.conn.execute(
                    "INSERT INTO desktop_procedures(scope,workspace,app_version,revision,enabled,prior_label,"
                    "failed_button,steps,report,last_approval,verified_at,successes,failures,task_type) "
                    "VALUES(?,?,?,?,1,?,?,?,?,?,?,1,2,'windows.buttons')",
                    ("lo", ws, "A" * 64, "r2", "Ready", "Export", json.dumps([["C", "D"]]), "", 10, 1800000000.0),
                )
            ranked = procedures.match_candidates(m, app_version="A" * 64)
            exp = json.dumps(procedures.export_sanitized(m))
            return [r["steps"][0][0] for r in ranked] == ["A", "C"] and "last_approval" not in exp and "revision" not in exp
        finally:
            m.close()


def _probe_learning_reteach() -> bool:
    from zeno import procedures
    from zeno.memory import Memory

    with tempfile.TemporaryDirectory() as td:
        m = Memory(Path(td) / "lr.db")
        try:
            ws = procedures.workspace(m)
            ident = f"1/2/3/{'A'*64}/{'B'*64}"
            steps = [["Start", "Ready"], ["Finalize", "Done"]]
            sc = procedures._scope(m, ident, "Sample", "acct", steps)
            with m._lock, m.conn:
                m.conn.execute(
                    "INSERT INTO desktop_procedures(scope,workspace,app_version,revision,enabled,prior_label,"
                    "failed_button,steps,report,last_approval,verified_at,successes,failures,task_type) "
                    "VALUES(?,?,?,?,0,?,?,?,?,?,?,1,2,'windows.buttons')",
                    (sc, ws, "A" * 64, "rv", "Ready", "Finalize", json.dumps([["Fix", "Done"]]), "", 1, 1800000000.0),
                )
                payload = {"identity": ident, "previous": "Ready", "steps": [["Fix", "Done"]],
                           "procedure": {"scope": sc, "workspace": ws, "revision": "rv", "teaching": True,
                                         "failed": "Finalize", "report": "", "generation": procedures._epoch(m)}}
                aid = m.conn.execute(
                    "INSERT INTO approvals(kind,detail,payload,status,created_at) VALUES('desktop_sequence','t',?,'done',1)",
                    (json.dumps(payload),),
                ).lastrowid
                m.conn.execute("INSERT INTO desktop_progress(approval_id,step,state) VALUES(?,1,'verified')", (aid,))
                procedures.record(m, aid)
            rec = procedures.list_records(m)[0]
            return rec["enabled"] and rec["failures"] == 0
        finally:
            m.close()


def _probe_tool_versioning() -> bool:
    from zeno import tool_builder
    from zeno.memory import Memory

    with tempfile.TemporaryDirectory() as td:
        m = Memory(Path(td) / "tv.db")
        try:
            v1, v2 = tool_builder.builtin("double"), tool_builder.builtin("triple")
            tool_builder.save_versioned(m, "s", v1)
            tool_builder.save_versioned(m, "s", v2)
            vers = tool_builder.list_versions(m, "s")
            ok_rev = tool_builder.revert_tool(m, "s")
            return len(vers) == 1 and ok_rev and tool_builder.evaluate(json.loads(tool_builder._lookup(m, "s")[0])["spec"], "5") == "10"
        finally:
            m.close()


def _probe_tool_verify_cases() -> bool:
    from zeno import tool_builder

    return (
        tool_builder.verify_cases(tool_builder.builtin("double"), [("2", "4"), ("7", "14")])["passed"]
        and not tool_builder.verify_cases(tool_builder.builtin("triple"), [("2", "4")])["passed"]
    )


def _probe_routing_complexity() -> bool:
    from zeno.providers import outcomes, router

    pol = outcomes.Policy(allowed=frozenset({"ollama"}), budget=0.0, ceilings={"ollama": 0.0})
    exp = router.explain_route(
        "code", "Refactor this Python module and write unit tests",
        candidates=[{"route": "gemini", "local": False}, {"route": "ollama", "local": True}],
        policy=pol, local_only=True,
    )
    return exp["complexity"]["tier"] == "coding" and exp["chosen"] == "ollama" and exp["rejected"][0]["reason"] == "not_allowed"


def _probe_system_memory() -> bool:
    import sys
    from zeno.providers import outcomes

    info = outcomes.system_memory()
    if sys.platform == "win32" and info is None:
        return False
    return info is None or (info["total_bytes"] >= info["available_bytes"] >= 0 and 0 <= info["load_pct"] <= 100)


def _probe_invoice_discount() -> bool:
    from zeno.invoice_multiline import parse_invoice_text

    res = parse_invoice_text(
        "Invoice: I3\nSupplier: N\nPO: P1\nCurrency: USD\nItem: S1 | 4 | 25.00\nDiscount: 10.00\nShipping: 5.00\nTotal: 95.00\n"
    )
    bad = parse_invoice_text(
        "Invoice: I4\nSupplier: N\nPO: P1\nCurrency: USD\nItem: S1 | 4 | 25.00\nDiscount: 10.00\nTotal: 150.00\n"
    )
    return res["computed_total"] == "95.00" and not res["issues"] and bad["computed_total"] == "90.00" and bool(bad["issues"])


def _probe_voice_abbrev() -> bool:
    from zeno import speech_stream

    return (
        speech_stream.ends_with_abbreviation("Dr.")
        and speech_stream.ends_with_abbreviation("Order No.", "5 is ready")
        and not speech_stream.ends_with_abbreviation("Check the list.")
    )


def _probe_phone_policy() -> bool:
    from zeno.connect import policy

    return (
        not policy.authorize("chat", "volume_get", False)[0]
        and policy.authorize("control", "get_battery", False)[0]
        and not policy.authorize("control", "file_delete", True)[0]
        and not policy.authorize("dangerous", "ui_tap", False)[0]
        and policy.authorize("dangerous", "ui_tap", True)[0]
    )


def _probe_workspace_relocate() -> bool:
    import hashlib
    from zeno import flowstate

    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        new_doc = root / "renamed.md"
        body = b"bench-relocate-v1"
        new_doc.write_bytes(body)
        dig = hashlib.sha256(body).hexdigest()
        res = flowstate.find_relocated_document(str(root / "old.md"), str(root), expected_sha256=dig)
        return res["status"] == "found" and Path(res["path"]).resolve() == new_doc.resolve()


def _probe_workspace_plan() -> bool:
    from zeno import flowstate

    plan = flowstate.plan_restore(
        {"tabs": ["https://u:pw@ex.org/a?t=secret", "https://open.ex/p"], "apps": ["notepad"]},
        existing_tabs=["https://open.ex/p"], running_apps=["notepad"], signed_out_hosts=["ex.org"],
    )
    return "secret" not in json.dumps(plan) and len(plan["skip_already_open"]) == 2 and len(plan["needs_signin"]) == 1


def _probe_evidence_file() -> bool:
    import hashlib
    from zeno import evidence_check

    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "r.md"
        f.write_text("# R\nJ2", encoding="utf-8")
        old_d = hashlib.sha256(b"# R\nJ1").hexdigest()
        cur_d = hashlib.sha256(f.read_bytes()).hexdigest()
        good = evidence_check.verify_claim({"evidence": {"file_fresh": {"path": str(f), "base_dir": td, "before_digest": old_d, "expected_text": "J2"}}})
        stale = evidence_check.verify_claim({"evidence": {"file_fresh": {"path": str(f), "base_dir": td, "before_digest": cur_d, "expected_text": "J2"}}})
        return good["verified"] and not stale["verified"]


def _probe_evidence_calc() -> bool:
    from decimal import getcontext
    from zeno import evidence_check

    prev_prec = getcontext().prec
    good = evidence_check.verify_claim({"evidence": {"calculation": {"items": [{"qty": "2", "unit_price": "15.50"}], "tax": "4.00", "claimed_total": "35.00"}}})
    bad = evidence_check.verify_claim({"evidence": {"calculation": {"items": [{"qty": "999999999999.99", "unit_price": "999999999999.99"}], "claimed_total": "1.00"}}})
    return good["verified"] and not bad["verified"] and getcontext().prec == prev_prec


_PROBES = {
    "001": _probe_export_receipt,
    "002": _probe_desktop_pause_guard,
    "003": _probe_desktop_discover,
    "016": _probe_learning_demotion,
    "017": _probe_learning_confidence,
    "018": _probe_learning_reteach,
    "026": _probe_capability_gap,
    "027": _probe_tool_versioning,
    "028": _probe_tool_verify_cases,
    "036": _probe_routing_summary,
    "037": _probe_routing_complexity,
    "038": _probe_system_memory,
    "046": _probe_invoice_math,
    "047": _probe_auto_policy,
    "048": _probe_invoice_discount,
    "066": _probe_voice_abbrev,
    "076": _probe_phone_policy,
    "086": _probe_workspace_preview,
    "087": _probe_workspace_relocate,
    "088": _probe_workspace_plan,
    "091": _probe_evidence_reject,
    "092": _probe_evidence_file,
    "093": _probe_evidence_calc,
}


def _case(key):
    if key in _PROBES:
        return ("verified" if _PROBES[key]() else "failed"), ""
    module, cls, method = CASES[key].split(".")
    name = f"tests.test_{module}.{cls}.test_{method}"
    result = unittest.TestResult()
    unittest.defaultTestLoader.loadTestsFromName(name).run(result)
    if result.errors or result.failures or result.unexpectedSuccesses:
        return "failed", "Rerun python -m unittest " + name
    if result.testsRun != 1 or result.skipped or result.expectedFailures:
        return "untested", "No conclusive execution of " + name
    return "verified", ""


def _worker(root):
    # Keep fixture changes, caches and route samples out of the owner's process.
    import socket
    from zeno import config
    config.STATE_ROOT = root
    config.CONFIG_DIR = root / "config"
    config.DATA_DIR = root / "data"
    config.CONFIG_DIR.mkdir()
    config.DATA_DIR.mkdir()
    def offline(event, args):
        if event in ("socket.connect", "socket.getaddrinfo"):
            host = args[1][0] if event == "socket.connect" else args[0]
            if host not in ("127.0.0.1", "::1", "localhost", None):
                raise PermissionError("External connections disabled during the benchmark.")
    sys.addaudithook(offline)
    with (root / "cases.jsonl").open("x", encoding="utf8") as log:
        for spec in load_specs():
            started = time.perf_counter()
            try:
                outcome, reason = _case(spec["id"])
            except Exception as exc:
                outcome, reason = "failed", type(exc).__name__
            row = dict(spec, outcome=outcome, ms=round((time.perf_counter()-started)*1000, 2))
            if reason:
                row["reason"] = reason
            print(json.dumps(row), file=log, flush=True)


def _summarize(cases):
    counts = {"verified": 0, "partial": 0, "failed": 0, "unsupported": 0, "untested": 0}
    durations: list[float] = []
    for row in cases:
        counts[row["outcome"]] += 1
        if row["outcome"] != "untested":
            durations.append(row["ms"])
    ordered = sorted(durations)
    p95 = ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))] if ordered else None
    return {
        "scope": "Zeno offline fixtures and component tests",
        "total": len(cases),
        "attempted": len(durations),
        **counts,
        "coverage": round(len(durations) / len(cases), 3),
        "median_ms": round(median(ordered), 2) if ordered else None,
        "p95_ms": p95,
        "competitors": {
            name: {"status": "not_run", "verified": None}
            for name in ("torvis", "openjarvis", "brahma_evo", "leon")
        },
        "cases": cases,
    }


def include_trials(report, trials):
    """Separate paired component trials from the hundred Zeno-only regressions."""
    for name in report["competitors"]:
        rows = [r for r in trials if r["reference"] == name]
        if not rows:
            continue
        pairs = {}
        for row in rows:
            if "blocked" in row:
                continue
            pairs.setdefault(row["case"], []).append(row)
        summary = dict(status="component_trials", verified=0, zeno_verified=0,
                       attempted=0, inconclusive=0, trials=rows)
        for runs in pairs.values():
            if (len(runs) != 2 or {r["repeat"] for r in runs} != {1,2}
                    or any(type(r[k]) is not bool for r in runs for k in ("zeno","other"))
                    or (runs[0]["zeno"],runs[0]["other"]) != (runs[1]["zeno"],runs[1]["other"])):
                summary["inconclusive"] += 1
                continue
            summary["attempted"] += 1
            summary["verified"] += int(runs[0]["other"])
            summary["zeno_verified"] += int(runs[0]["zeno"])
        if any("blocked" in r for r in rows) or summary["inconclusive"]:
            summary["status"] = "incomplete"
            if not summary["attempted"]:
                summary["verified"] = summary["zeno_verified"] = None
        report["competitors"][name] = summary


def run_suite() -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="zeno-bench-") as folder:
        env = dict(os.environ, HF_HUB_OFFLINE="1", OLLAMA_NO_CLOUD="1", PYTHONIOENCODING="utf-8")
        subprocess.run([sys.executable, "-B", "-m", "scripts.check_benchmark_100", "--worker", folder],
                       cwd=_ROOT, env=env, check=True, timeout=300, stdout=subprocess.DEVNULL)
        rows = [json.loads(s) for s in (Path(folder)/"cases.jsonl").read_text("utf8").splitlines()]
        if [r["id"] for r in rows] != [s["id"] for s in load_specs()]:
            raise RuntimeError("Incomplete benchmark run")
        return _summarize(rows)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--worker":
        _worker(Path(sys.argv[2]))
    else:
        import argparse
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--downloads", type=Path, help="Run additional paired trials with the local references")
        parser.add_argument("--torvis", type=Path, help="Torvis installation with dashboard template")
        args = parser.parse_args()
        if bool(args.downloads) != bool(args.torvis):
            parser.error("Supply both reference directories or neither.")
        report = run_suite()
        if args.downloads:
            from scripts.compare_local import run
            include_trials(report, run(args.downloads, args.torvis))
        print(json.dumps(report, indent=2))
        incomplete = any(r["status"] == "incomplete" for r in report["competitors"].values())
        sys.exit(int(incomplete or report["verified"] != report["total"]))
