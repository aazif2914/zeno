"""Regression tests for Phases 2, 3, 4, 8, 9, and 10 (local zero-bloat contracts)."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import tempfile
import unittest

from zeno.memory import Memory


class Phase2LearningTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)
        self.mem = Memory(self.root / "p2.db")
        self.addCleanup(self.mem.close)

    def test_failure_demotion_auto_disables_and_enable_resets_counter(self):
        from zeno import procedures

        ws = procedures.workspace(self.mem)
        with self.mem._lock, self.mem.conn:
            pid = self.mem.conn.execute(
                "INSERT INTO desktop_procedures(scope,workspace,app_version,revision,enabled,prior_label,"
                "failed_button,steps,report,last_approval,verified_at,successes,task_type) "
                "VALUES(?,?,?,?,1,?,?,?,?,?,?,2,'windows.buttons')",
                ("sc1", ws, "a" * 64, "rev1", "Stopped", "Export",
                 json.dumps([["Refresh", "Refreshed"], ["Run", "Ready"]]), "r1.md", 10, 1800000000.0),
            ).lastrowid
        fix = {"scope": "sc1", "workspace": ws, "revision": "rev1", "teaching": False}
        self.assertEqual(procedures.record_failure(self.mem, {"scope": "sc1", "workspace": ws, "revision": "rev1", "teaching": True}), {"failures": 0, "disabled": False})
        self.assertEqual(procedures.record_failure(self.mem, {"scope": ["bad"], "workspace": ws, "revision": "rev1", "teaching": False}), {"failures": 0, "disabled": False})
        self.assertEqual(procedures.record_failure(self.mem, fix), {"failures": 1, "disabled": False})
        self.assertEqual(procedures.record_failure(self.mem, fix), {"failures": 2, "disabled": False})
        third = procedures.record_failure(self.mem, fix)
        self.assertEqual(third, {"failures": 3, "disabled": True})
        self.assertFalse(procedures.current(self.mem, fix))

        self.mem.close()
        reopened = Memory(self.root / "p2.db")
        self.addCleanup(reopened.close)
        recs = procedures.list_records(reopened)
        self.assertEqual(recs[0]["failures"], 3)
        self.assertFalse(recs[0]["enabled"])
        rev_after = reopened.conn.execute("SELECT revision FROM desktop_procedures WHERE id=?", (pid,)).fetchone()[0]
        self.assertNotEqual(rev_after, "rev1")

        # Re-enabling resets failure budget so one glitch won't immediately auto-disable again
        ok, updated = procedures.mutate_record(reopened, "enable", pid)
        self.assertTrue(ok)
        self.assertTrue(updated[0]["enabled"])
        self.assertEqual(updated[0]["failures"], 0)
        new_rev = reopened.conn.execute("SELECT revision FROM desktop_procedures WHERE id=?", (pid,)).fetchone()[0]
        self.assertEqual(
            procedures.record_failure(reopened, {"scope": "sc1", "workspace": ws, "revision": new_rev, "teaching": False}),
            {"failures": 1, "disabled": False},
        )
        # Missing teaching key or active transaction must not burn failure budget
        self.assertEqual(
            procedures.record_failure(reopened, {"scope": "sc1", "workspace": ws, "revision": new_rev}),
            {"failures": 0, "disabled": False},
        )
        reopened.conn.execute("BEGIN")
        try:
            self.assertEqual(
                procedures.record_failure(reopened, {"scope": "sc1", "workspace": ws, "revision": new_rev, "teaching": False}),
                {"failures": 0, "disabled": False},
            )
        finally:
            reopened.conn.rollback()

        # Legacy DB missing failures column migrates lazily via _ensure_failures_col + recall() exposes failures
        legacy_db = self.root / "legacy.db"
        lmem = Memory(legacy_db)
        self.addCleanup(lmem.close)
        lws = procedures.workspace(lmem)
        with lmem._lock, lmem.conn:
            lmem.conn.execute("DROP TABLE desktop_procedures")
            lmem.conn.execute(
                "CREATE TABLE desktop_procedures(id INTEGER PRIMARY KEY AUTOINCREMENT, scope TEXT UNIQUE NOT NULL, "
                "workspace TEXT NOT NULL, app_version TEXT NOT NULL, revision TEXT NOT NULL, enabled INTEGER NOT NULL, "
                "prior_label TEXT NOT NULL, failed_button TEXT NOT NULL, steps TEXT NOT NULL, report TEXT NOT NULL, "
                "last_approval INTEGER NOT NULL, verified_at REAL NOT NULL, successes INTEGER NOT NULL, "
                "task_type TEXT NOT NULL DEFAULT 'windows.buttons')"
            )
            ident = f"1/2/3/{'A'*64}/{'B'*64}"
            steps = [["Start", "Ready"], ["Finalize", "Done"]]
            lscope = procedures._scope(lmem, ident, "Sample", "acct", steps)
            lmem.conn.execute(
                "INSERT INTO desktop_procedures(scope,workspace,app_version,revision,enabled,prior_label,"
                "failed_button,steps,report,last_approval,verified_at,successes) VALUES(?,?,?,?,1,?,?,?,?,?,?,1)",
                (lscope, lws, "A" * 64, "lrev", "Ready", "Finalize", json.dumps([["Refresh", "Done"]]), "", 1, 1800000000.0),
            )
        lfix = {"scope": lscope, "workspace": lws, "revision": "lrev", "teaching": False}
        self.assertEqual(procedures.record_failure(lmem, lfix), {"failures": 1, "disabled": False})
        recalled = procedures.recall(lmem, ident, "Sample", "acct", steps)
        self.assertIsNotNone(recalled)
        self.assertEqual(recalled[1]["failures"], 1)

        # Disable (keeps failures=1), then re-teach via procedures.record() resets failures back to 0
        lid = procedures.list_records(lmem)[0]["id"]
        self.assertTrue(procedures.mutate_record(lmem, "disable", lid)[0])
        self.assertEqual(procedures.list_records(lmem)[0]["failures"], 1)
        disabled_rev = lmem.conn.execute("SELECT revision FROM desktop_procedures WHERE id=?", (lid,)).fetchone()[0]
        payload = {
            "identity": ident, "previous": "Ready", "steps": [["Refresh", "Done"]],
            "procedure": {"scope": lscope, "workspace": lws, "revision": disabled_rev, "teaching": True,
                          "failed": "Finalize", "report": "", "generation": procedures._epoch(lmem)},
        }
        with lmem._lock, lmem.conn:
            aid = lmem.conn.execute(
                "INSERT INTO approvals(kind,detail,payload,status,created_at) VALUES('desktop_sequence','t',?,'done',1)",
                (json.dumps(payload),),
            ).lastrowid
            lmem.conn.execute("INSERT INTO desktop_progress(approval_id,step,state) VALUES(?,1,'verified')", (aid,))
            procedures.record(lmem, aid)
        self.assertEqual(procedures.list_records(lmem)[0]["failures"], 0)

    def test_desktop_step_failure_burns_budget_but_pause_and_focus_do_not(self):
        from unittest.mock import patch
        from zeno import desktop_tasks, procedures

        ws = procedures.workspace(self.mem)
        ident = f"1/2/3/{'A'*64}/{'B'*64}"
        with self.mem._lock, self.mem.conn:
            self.mem.conn.execute(
                "INSERT INTO desktop_procedures(scope,workspace,app_version,revision,enabled,prior_label,"
                "failed_button,steps,report,last_approval,verified_at,successes,task_type) "
                "VALUES(?,?,?,?,1,?,?,?,?,?,?,1,'windows.buttons')",
                ("sc_dt", ws, "A" * 64, "rev_dt", "Ready", "Export",
                 json.dumps([["Refresh", "Done"]]), "", 10, 1800000000.0),
            )
        import time
        data = {
            "window": "Sample", "identity": ident, "rid": "r1", "workspace": ws,
            "steps": [["Refresh", "Done"]], "expires": time.time() + 100,
            "procedure": {"scope": "sc_dt", "workspace": ws, "revision": "rev_dt", "start": 0,
                          "failed": "Export", "report": "", "teaching": False},
        }
        with patch.object(desktop_tasks, "_step", side_effect=ValueError(desktop_tasks._FAILURE[18])):
            res = desktop_tasks.execute(self.mem, data, aid=1)
            self.assertEqual(res.status, "failed")
        with patch.object(desktop_tasks, "_step", side_effect=ValueError(desktop_tasks._FAILURE[22])):
            desktop_tasks.execute(self.mem, data, aid=2)
        self.assertEqual(procedures.list_records(self.mem)[0]["failures"], 0)

        with patch.object(desktop_tasks, "_step", side_effect=desktop_tasks.UnavailableButton("gone")):
            desktop_tasks.execute(self.mem, data, aid=3)
        self.assertEqual(procedures.list_records(self.mem)[0]["failures"], 1)
        with patch.object(desktop_tasks, "_step", side_effect=RuntimeError("timeout")):
            desktop_tasks.execute(self.mem, data, aid=4)
        self.assertEqual(procedures.list_records(self.mem)[0]["failures"], 2)


class Phase3CapabilityTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)
        self.mem = Memory(self.root / "p3.db")
        self.addCleanup(self.mem.close)

    def test_distinguishes_auth_and_provider_issues_from_missing_tool(self):
        from zeno import tool_builder

        for msg, expected_kind, expected_propose in (
            ("Gmail login expired; reconnect your account.", "expired_login", False),
            ("Session expired, I don't have a tool", "expired_login", False),
            ("Expired token, I don't have a tool", "expired_login", False),
            ("Expired session, I don't have a tool", "expired_login", False),
            ("HTTP/1.1 401 while fetching inbox", "expired_login", False),
            ("HTTP status: 401", "expired_login", False),
            ("Authentication failed, I don't have a tool", "expired_login", False),
            ("Not logged in, no tool", "expired_login", False),
            ("Missing permission scope gmail.readonly", "missing_permission", False),
            ("Missing permissions, I don't have a tool", "missing_permission", False),
            ("Insufficient permissions, I don't have a tool", "missing_permission", False),
            ("Permission denied, I don't have a tool", "missing_permission", False),
            ("Service unavailable or timed out.", "unavailable_provider", False),
            ("Request was rate limited; I don't have a tool", "unavailable_provider", False),
            ("I don't have a tool to compute GST split.", "missing_tool", True),
            ("I don't have a tool to format grant proposals", "missing_tool", True),
            ("I don't have a tool to parse sign-in logs", "missing_tool", True),
            ("I don't have a tool for 401(k)", "missing_tool", True),
            ("Sending arbitrary SMS is unsupported.", "unsupported_operation", False),
        ):
            res = tool_builder.classify_gap(msg)
            self.assertEqual(res["kind"], expected_kind, msg)
            self.assertEqual(res["propose_tool"], expected_propose, msg)

    def test_tool_version_update_revert_cap_and_forget_purge(self):
        from zeno import tool_builder

        v1 = tool_builder.builtin("double")
        v2 = tool_builder.builtin("triple")
        v3 = tool_builder.builtin("double")
        v4 = tool_builder.builtin("triple")
        self.assertEqual(tool_builder.save_versioned(self.mem, "scaler", v1), 1)
        self.assertEqual(tool_builder.save_versioned(self.mem, "scaler", v2), 2)
        self.assertEqual(tool_builder.save_versioned(self.mem, "scaler", v3), 3)
        self.assertEqual(tool_builder.save_versioned(self.mem, "scaler", v4), 4)
        self.assertEqual(tool_builder.evaluate(json.loads(tool_builder._lookup(self.mem, "scaler")[0])["spec"], "5"), "15")

        self.mem.close()
        reopened = Memory(self.root / "p3.db")
        self.addCleanup(reopened.close)
        self.assertTrue(tool_builder.revert_tool(reopened, "scaler"))
        self.assertEqual(tool_builder.evaluate(json.loads(tool_builder._lookup(reopened, "scaler")[0])["spec"], "5"), "10")
        self.assertTrue(tool_builder.revert_tool(reopened, "scaler"))
        self.assertTrue(tool_builder.revert_tool(reopened, "scaler"))
        self.assertFalse(tool_builder.revert_tool(reopened, "scaler"))

        # Cap retained versions at 10 (evict oldest version 1, retain 2..11)
        for idx in range(12):
            tool_builder.save_versioned(reopened, "capped", v1 if idx % 2 == 0 else v2)
        kept = [
            r[0] for r in reopened.conn.execute(
                "SELECT version FROM personal_tool_versions WHERE name='capped' ORDER BY version"
            ).fetchall()
        ]
        self.assertEqual(kept, list(range(2, 12)))
        self.assertFalse(tool_builder.revert_tool(reopened, "bad/name!"))

        # UNIQUE(workspace, name, version) enforced and workspace isolation respected
        import sqlite3
        with self.assertRaises(sqlite3.IntegrityError):
            with reopened._lock, reopened.conn:
                reopened.conn.execute(
                    "INSERT INTO personal_tool_versions(workspace,name,version,spec) VALUES(?,?,?,?)",
                    (reopened.workspace_slug, "capped", 2, json.dumps(v1)),
                )
        other_ws = reopened.workspace_slug + "-other"
        with reopened._lock, reopened.conn:
            reopened.conn.execute(
                "INSERT INTO personal_tool_versions(workspace,name,version,spec) VALUES(?,?,?,?)",
                (other_ws, "purgeable", 1, json.dumps(v1)),
            )

        # revert_tool on missing tool row returns False without deleting archive
        tool_builder.save_versioned(reopened, "ghost", v1)
        tool_builder.save_versioned(reopened, "ghost", v2)
        with reopened._lock, reopened.conn:
            reopened.conn.execute("DELETE FROM personal_tools WHERE name='ghost'")
        self.assertFalse(tool_builder.revert_tool(reopened, "ghost"))
        self.assertEqual(
            reopened.conn.execute("SELECT COUNT(*) FROM personal_tool_versions WHERE name='ghost'").fetchone()[0],
            1,
        )

        # tool_forget with stale saved spec preserves versions; matching spec purges this workspace only
        from types import SimpleNamespace
        tool_builder.save_versioned(reopened, "purgeable", v1)
        tool_builder.save_versioned(reopened, "purgeable", v2)
        stale = tool_builder.dispatch(
            SimpleNamespace(memory=reopened), "tool_forget", {"name": "purgeable", "saved": "{}"}
        )
        self.assertEqual(stale.status, "failed")
        self.assertEqual(
            reopened.conn.execute(
                "SELECT COUNT(*) FROM personal_tool_versions WHERE workspace=? AND name='purgeable'",
                (reopened.workspace_slug,),
            ).fetchone()[0],
            1,
        )
        saved_spec = tool_builder._lookup(reopened, "purgeable")[0]
        res = tool_builder.dispatch(
            SimpleNamespace(memory=reopened), "tool_forget", {"name": "purgeable", "saved": saved_spec}
        )
        self.assertEqual(res.status, "done")
        self.assertEqual(
            reopened.conn.execute(
                "SELECT COUNT(*) FROM personal_tool_versions WHERE workspace=? AND name='purgeable'",
                (reopened.workspace_slug,),
            ).fetchone()[0],
            0,
        )
        self.assertEqual(
            reopened.conn.execute(
                "SELECT COUNT(*) FROM personal_tool_versions WHERE workspace=? AND name='purgeable'",
                (other_ws,),
            ).fetchone()[0],
            1,
        )


class Phase4RoutingTests(unittest.TestCase):
    def test_summary_warm_flag_clear_and_safe_persistence(self):
        from zeno.providers import outcomes

        self.addCleanup(outcomes.clear)
        outcomes.clear()
        t1 = outcomes.record("chat", "r1", "secret-model", "answered", 400, 120, identity=outcomes.signature("r1", "secret-key", "secret-model"), warm=False, verified=True, cost=None, peak_bytes=1000)
        t2 = outcomes.record("chat", "r1", "secret-model", "answered", 150, 40, identity=outcomes.signature("r1", "secret-key", "secret-model"), warm=True, verified=False, cost=0.02, peak_bytes=1200)
        t3 = outcomes.record("code", "r2", "m2", "answered", 200, None, identity=outcomes.signature("r2", "k2", "m2"), warm="yes", verified=True, cost=None, peak_bytes=None)
        self.assertTrue(t1 and t2 and t3)
        summary = outcomes.summary_by_task()
        entry = summary["chat"][0]
        self.assertEqual((entry["route"], entry["wins"], entry["losses"], entry["warm_count"], entry["cold_count"]), ("r1", 1, 1, 1, 1))
        self.assertEqual((entry["median_first_ms"], entry["median_total_ms"], entry["known_cost"]), (80.0, 275.0, 0.02))
        code_entry = summary["code"][0]
        self.assertIsNone(code_entry["median_first_ms"])
        self.assertIsNone(code_entry["median_peak_bytes"])
        self.assertIsNone(code_entry["known_cost"])
        self.assertEqual((code_entry["warm_count"], code_entry["cold_count"]), (0, 0))

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            path = root / "outcomes.json"
            outcomes.save_summary(path, base_dir=root)
            raw = path.read_text(encoding="utf-8")
            self.assertNotIn("secret-model", raw)
            self.assertNotIn("secret-key", raw)
            self.assertEqual(outcomes.load_summary(path, base_dir=root)["chat"][0]["wins"], 1)
            self.assertEqual(outcomes.load_summary(root / "missing.json", base_dir=root), {})
            corrupt = root / "bad.json"
            corrupt.write_text("{not-json", encoding="utf-8")
            self.assertEqual(outcomes.load_summary(corrupt, base_dir=root), {})
            with tempfile.TemporaryDirectory() as other_td:
                outside = Path(other_td) / "outside_outcomes.json"
                outside.write_text(raw, encoding="utf-8")
                self.assertEqual(outcomes.load_summary(outside, base_dir=root), {})
            tampered = root / "tampered.json"
            tampered.write_text(json.dumps({"chat": [{"route": "r1", "wins": "hacked", "prompt": "secret"}]}), encoding="utf-8")
            self.assertEqual(outcomes.load_summary(tampered, base_dir=root), {})
            # Valid row with extra unknown key must strip unknown key without dropping the row
            extra_key = root / "extra.json"
            extra_key.write_text(json.dumps({"chat": [{
                "route": "r1", "samples": 2, "wins": 1, "losses": 1, "warm_count": 1, "cold_count": 1,
                "median_first_ms": 50, "median_total_ms": 100, "median_peak_bytes": None, "known_cost": 0.01,
                "prompt": "must-strip",
            }]}), encoding="utf-8")
            loaded_extra = outcomes.load_summary(extra_key, base_dir=root)
            self.assertEqual(loaded_extra["chat"][0]["wins"], 1)
            self.assertNotIn("prompt", loaded_extra["chat"][0])
            # Reject inconsistent counts, empty route, NaN/Inf/bool, oversized, empty path, root-relative, base_dir itself
            bad_rows = root / "bad_rows.json"
            bad_rows.write_text(json.dumps({"chat": [
                {"route": "", "samples": 1, "wins": 1, "losses": 0, "warm_count": 0, "cold_count": 0},
                {"route": "r1", "samples": 1, "wins": 5, "losses": 0, "warm_count": 0, "cold_count": 0},
                {"route": "r1", "samples": 1, "wins": True, "losses": 0, "warm_count": 0, "cold_count": 0},
                {"route": "r1", "samples": 1, "wins": 1, "losses": 0, "warm_count": 0, "cold_count": 0, "known_cost": float("inf")},
            ]}), encoding="utf-8")
            self.assertEqual(outcomes.load_summary(bad_rows, base_dir=root), {})
            huge = root / "huge.json"
            huge.write_bytes(b" " * 1_048_577)
            self.assertEqual(outcomes.load_summary(huge, base_dir=root), {})
            self.assertEqual(outcomes.load_summary("", base_dir=root), {})
            self.assertEqual(outcomes.load_summary(r"\root_rel.json"), {})
            self.assertEqual(outcomes.load_summary(root / ".." / root.name / "outcomes.json", base_dir=root / "sub"), {})
            self.assertEqual(outcomes.load_summary(root, base_dir=root), {})
            with self.assertRaises(ValueError):
                outcomes.save_summary(root, base_dir=root)
        outcomes.clear()
        self.assertEqual(outcomes.summary_by_task(), {})


class Phase8FlowStateTests(unittest.TestCase):
    def test_preview_masks_url_secrets_userinfo_rejects_unc_and_retries_failed_only(self):
        from zeno import flowstate

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            doc_ok = root / "notes.md"
            doc_ok.write_text("ok", encoding="utf-8")
            doc_missing = root / "renamed.md"
            rec = {
                "folders": [str(root)],
                "apps": ["notepad", r"..\evil.exe"],
                "tabs": [
                    "https://alice:s3cr3t@example.org/app;session=99?token=secret123#frag",
                    "https://example.org/cb/sk-proj-1234567890abcdef",
                    "https://example.org/a\r\nHeader:x",
                    "https://open.example/page",
                    "https://[invalid/x",
                ],
                "documents": [
                    str(doc_ok), str(doc_missing),
                    r"\\server\share\doc.txt", r"\/server/share\doc.txt",
                    r"\Windows\System32\cmd.exe", r"C:rel.txt",
                    r"C:\x\api_key=sk-secret1234567890\a.md",
                ],
            }
            preview = flowstate.preview_snapshot(
                rec,
                existing_tabs=["https://open.example/page"],
                running_apps=["notepad"],
                signed_out_hosts=["example.org"],
            )
            flat = json.dumps(preview)
            for secret in ("s3cr3t", "alice", "session=99", "secret123", "frag", "sk-proj-1234567890abcdef", "sk-secret1234567890", "Header:x"):
                self.assertNotIn(secret, flat)
            by_target = {r["target"]: r["state"] for r in preview["items"]}
            self.assertEqual(by_target[str(doc_ok)], "ready")
            self.assertEqual(by_target[str(doc_missing)], "missing")
            self.assertEqual(by_target[r"\\server\share\doc.txt"], "missing")
            self.assertEqual(by_target[r"\/server/share\doc.txt"], "missing")
            self.assertEqual(by_target[r"\Windows\System32\cmd.exe"], "missing")
            self.assertEqual(by_target[r"C:rel.txt"], "missing")
            self.assertEqual(by_target[r"..\evil.exe"], "missing")
            self.assertEqual(by_target["notepad"], "already_open")
            self.assertEqual(by_target["https://example.org/app"], "signed_out")
            self.assertEqual(by_target["https://open.example/page"], "already_open")
            self.assertEqual(preview["ready"], 2)
            self.assertEqual(preview["already_open"], 2)
            self.assertEqual(preview["signed_out"], 2)
            self.assertEqual(preview["missing"], 9)

            self.assertEqual(flowstate.preview_snapshot(None)["items"], [])
            failed = flowstate.retry_failed([
                {"kind": "folders", "target": str(root), "ok": True},
                {"kind": "documents", "target": str(doc_missing), "ok": False},
                {"kind": "tabs", "target": "https://a.test", "ok": "false"},
            ])
            self.assertEqual(len(failed), 2)


class Phase9EvidenceTests(unittest.TestCase):
    def test_rejects_fabricated_claims_stale_shots_bad_math_wrong_account_and_denied_children(self):
        from zeno import evidence_check

        bare = evidence_check.verify_claim({"claimed": "done"})
        self.assertFalse(bare["verified"])
        self.assertEqual(bare["status"], "rejected")

        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "out.md"
            f.write_text("# Report\nJob-2", encoding="utf-8")
            old_digest = hashlib.sha256(b"# Report\nJob-1").hexdigest()
            ok = evidence_check.verify_claim({
                "claimed": "done",
                "evidence": {
                    "file_fresh": {"path": str(f), "base_dir": td, "before_digest": old_digest, "expected_text": "Job-2"},
                    "calculation": {"items": [{"qty": "2", "unit_price": "15.50"}], "tax": "4.00", "shipping": "5.00", "discount": "1.00", "claimed_total": "39.00"},
                    "account_match": {"expected": "acct-A", "observed": "acct-A"},
                    "screenshot": {"age_seconds": 5, "max_age_seconds": 30},
                    "children": [{"id": "c1", "status": "done"}],
                },
            })
            self.assertTrue(ok["verified"])
            self.assertEqual(ok["status"], "verified")

            cur_upper = hashlib.sha256(f.read_bytes()).hexdigest().upper()
            bad = evidence_check.verify_claim({
                "claimed": "done",
                "evidence": {
                    "file_fresh": {"path": str(f), "base_dir": td, "before_digest": cur_upper, "expected_text": "Job-2"},
                    "calculation": {"items": [{"qty": "2", "unit_price": "15.50"}], "claimed_total": "99.00"},
                    "account_match": {"expected": "acct-A", "observed": "acct-B"},
                    "screenshot": {"age_seconds": 120, "max_age_seconds": 30},
                    "children": [{"id": "c1", "status": "done"}, {"id": "c2", "status": "denied"}],
                },
            })
            self.assertFalse(bad["verified"])
            self.assertEqual(bad["status"], "rejected")
            self.assertEqual(len(bad["reasons"]), 5)

            # Missing before_digest, empty/non-dict children, invalid screenshot caps, calc overflow (<=200 items),
            # empty file, missing expected_text, outside base_dir, unrecognized keys, and mixed key types
            empty_file = Path(td) / "empty.md"
            empty_file.write_bytes(b"")
            with tempfile.TemporaryDirectory() as other_td:
                outside = Path(other_td) / "out.md"
                outside.write_text("Job-2", encoding="utf-8")
                for case in (
                    {"file_fresh": {"path": str(f), "base_dir": td, "expected_text": "Job-2"}},
                    {"file_fresh": {"path": str(empty_file), "base_dir": td, "before_digest": old_digest}},
                    {"file_fresh": {"path": str(f), "base_dir": td, "before_digest": old_digest, "expected_text": "NOPE"}},
                    {"file_fresh": {"path": str(outside), "base_dir": td, "before_digest": old_digest}},
                    {"children": []},
                    {"children": ["bad"]},
                    {"screenshot": {"age_seconds": 1e9, "max_age_seconds": math.inf}},
                    {"screenshot": {"age_seconds": 0, "max_age_seconds": 0}},
                    {"screenshot": {"age_seconds": 1, "max_age_seconds": True}},
                    {"account_match": {"expected": True, "observed": True}},
                    {"calculation": {"items": [{"qty": "999999999999.99", "unit_price": "999999999999.99"}] * 20, "claimed_total": "1.00"}},
                    {"calculation": {"items": [{"qty": "999999999999.99", "unit_price": "999999999999.99"}] * 201, "claimed_total": "1.00"}},
                    {"bogus": True},
                    {1: "a", "foo": "b"},
                ):
                    res = evidence_check.verify_claim({"claimed": "done", "evidence": case})
                    self.assertFalse(res["verified"], case)
                    self.assertEqual(res["status"], "rejected", case)


class Phase10BenchmarkTests(unittest.TestCase):
    def test_benchmark_100_has_exact_counts_and_honest_competitor_slots(self):
        from scripts import check_benchmark_100 as bench
        from zeno.providers import outcomes

        self.addCleanup(outcomes.clear)
        outcomes.clear()
        outcomes.record("pre", "r_pre", "m_pre", "answered", 50, 10, identity=outcomes.signature("r_pre", "k", "m_pre"), verified=True)
        before_samples = list(outcomes._samples)

        specs = bench.load_specs()
        self.assertEqual(len(specs), 100)
        self.assertEqual([s["id"] for s in specs], [f"{i:03d}" for i in range(1, 101)])

        report = bench.run_suite()
        self.assertEqual(list(outcomes._samples), before_samples)
        self.assertEqual(report["total"], 100)
        self.assertEqual(report["verified"], 100, [c for c in report["cases"] if c["outcome"] != "verified"])
        self.assertEqual(report["failed"], 0)
        self.assertEqual(report["untested"], 0)
        self.assertEqual(report["coverage"], 1.0)
        self.assertEqual(len({c["scenario"] for c in report["cases"]}), 100)
        self.assertEqual(
            report["verified"] + report["partial"] + report["failed"]
            + report["unsupported"] + report["untested"],
            100,
        )
        for comp in ("torvis", "openjarvis", "brahma_evo", "leon"):
            self.assertEqual(report["competitors"][comp], {"status": "not_run", "verified": None})


if __name__ == "__main__":
    unittest.main()
