"""Tests for competitive-edge upgrades across OpenJarvis, Leon, Brahma Evo, and Torvis turfs."""
from __future__ import annotations

from decimal import getcontext, localcontext
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from zeno.memory import Memory


class OpenJarvisTurfTests(unittest.TestCase):
    def test_system_memory_and_tok_per_sec_and_complexity_and_explain(self):
        from zeno.providers import outcomes, router

        mem_info = outcomes.system_memory()
        if sys.platform == "win32":
            self.assertIsNotNone(mem_info)
        if mem_info is not None:
            self.assertGreater(mem_info["total_bytes"], 0)
            self.assertGreaterEqual(mem_info["total_bytes"], mem_info["available_bytes"])
            self.assertGreaterEqual(mem_info["available_bytes"], 0)
            self.assertTrue(0 <= mem_info["load_pct"] <= 100)

        self.addCleanup(outcomes.clear)
        outcomes.clear()
        outcomes.record("code", "r1", "m1", "answered", 2000, 120, identity=outcomes.signature("r1", "k", "m1"), output_tokens=120, verified=True, warm=True)
        outcomes.record("code", "r1", "m1", "answered", 1000, 80, identity=outcomes.signature("r1", "k", "m1"), output_tokens=True, verified=True)
        outcomes.record("code", "r1", "m1", "failed", 1000, 80, identity=outcomes.signature("r1", "k", "m1"), output_tokens=500, verified=False)
        outcomes.record("code", "r1", "m1", "answered", 1000, 80, identity=outcomes.signature("r1", "k", "m1"), output_tokens=-10, verified=True)
        outcomes.record("code", "r1", "m1", "answered", 1000, 80, identity=outcomes.signature("r1", "k", "m1"), output_tokens=1.5, verified=True)
        outcomes.record("code", "r1", "m1", "answered", 5e-324, 1, identity=outcomes.signature("r1", "k", "m1"), output_tokens=10, verified=True)
        outcomes.record("code", "r1", "m1", "answered", 1000, 1, identity=outcomes.signature("r1", "k", "m1"), output_tokens=10**400, verified=True)
        outcomes.record("code", "r1", "m1", "answered", 10**400, 1, identity=outcomes.signature("r1", "k", "m1"), output_tokens=10, verified=True)
        outcomes.record("code", "r1", "m1", "answered", float("inf"), 1, identity=outcomes.signature("r1", "k", "m1"), output_tokens=10, verified=True)
        outcomes.record("code", "r1", "m1", "partial", 1000, 1, identity=outcomes.signature("r1", "k", "m1"), output_tokens=999, verified=False)
        outcomes.record("code", "r2", "m2", "answered", 0, 10, identity=outcomes.signature("r2", "k", "m2"), output_tokens=50, verified=True)
        by_route = {r["route"]: r for r in outcomes.summary_by_task()["code"]}
        self.assertEqual(by_route["r1"]["median_tok_per_sec"], 60.0)
        self.assertIsNone(by_route["r2"]["median_tok_per_sec"])

        # Huge finite tok_per_sec median overflow stays None (valid JSON)
        outcomes.clear()
        outcomes.record("big", "rb", "mb", "answered", 1, 1, identity=outcomes.signature("rb", "k", "mb"), output_tokens=10**305, verified=True)
        outcomes.record("big", "rb", "mb", "answered", 1, 1, identity=outcomes.signature("rb", "k", "mb"), output_tokens=10**305, verified=True)
        self.assertIsNone(outcomes.summary_by_task()["big"][0]["median_tok_per_sec"])
        outcomes.clear()
        outcomes.record("code", "r1", "m1", "answered", 2000, 120, identity=outcomes.signature("r1", "k", "m1"), output_tokens=120, verified=True, warm=True)

        # Backward compatibility: old JSON lacking median_tok_per_sec loads cleanly
        with tempfile.TemporaryDirectory() as td:
            old_path = Path(td) / "old.json"
            old_path.write_text(json.dumps({"chat": [{
                "route": "r1", "samples": 1, "wins": 1, "losses": 0, "warm_count": 1, "cold_count": 0,
                "median_first_ms": 50, "median_total_ms": 100, "median_peak_bytes": None, "known_cost": 0.0,
            }]}), encoding="utf-8")
            loaded = outcomes.load_summary(old_path, base_dir=td)
            self.assertIsNone(loaded["chat"][0]["median_tok_per_sec"])

        trivial = router.classify_complexity("hi")
        self.assertEqual(trivial["tier"], "trivial")
        self.assertLessEqual(trivial["score"], 25)
        coding = router.classify_complexity("Refactor this Python module and write unit tests for the database schema")
        self.assertEqual(coding["tier"], "coding")
        self.assertEqual(coding["recommended_tier"], "opencode")
        vision = router.classify_complexity("Analyze this screenshot", has_image=True)
        self.assertEqual(vision["tier"], "vision")
        workflow = router.classify_complexity("First compare invoices, then draft reply, then hold stock, finally summarize risk")
        self.assertEqual(workflow["tier"], "workflow")
        opt = router.classify_complexity("optimize this schedule")
        self.assertEqual(opt["tier"], "complex")
        self.assertIn("reasoning", opt["signals"])
        self.assertIn("reasoning", router.classify_complexity("optimise the architect plan")["signals"])
        self.assertNotIn("sk-secret1234567890", json.dumps(router.classify_complexity("debug sk-secret1234567890")))

        pol = outcomes.Policy(
            allowed=frozenset({"groq", "cool_only", "ollama", "bad_local", "bad_ram", "big_int_ram", "bool_ram", "neg_ram", "nan_ram", "huge_ram", "sk-proj-secret1234567890"}),
            budget=0.01,
            ceilings={"groq": 0.05, "cool_only": 0.0, "ollama": 0.0, "bad_local": 0.0, "bad_ram": 0.0, "big_int_ram": 0.0, "bool_ram": 0.0, "neg_ram": 0.0, "nan_ram": 0.0, "huge_ram": 0.0, "sk-proj-secret1234567890": 0.0},
        )
        # Route selection should not depend on the test host's live memory pressure.
        ram = patch.object(outcomes, "system_memory", return_value={
            "available_bytes": 512 * 1024**2, "total_bytes": 1024**3, "load_pct": 50})
        ram.start()
        self.addCleanup(ram.stop)
        exp = router.explain_route(
            "sk-proj-secret1234567890", "hi",
            candidates=[
                {"route": "gemini", "local": False},
                {"route": "groq", "local": False},
                {"route": "cool_only", "local": True, "cooldown": True},
                {"route": "sk-proj-secret1234567890", "local": False},
                {"route": "bad_local", "local": "false"},
                {"route": "bad_ram", "local": True, "min_ram_mb": float("inf")},
                {"route": "big_int_ram", "local": True, "min_ram_mb": 10**400},
                {"route": "bool_ram", "local": True, "min_ram_mb": True},
                {"route": "neg_ram", "local": True, "min_ram_mb": -5},
                {"route": "nan_ram", "local": True, "min_ram_mb": float("nan")},
                {"route": "huge_ram", "local": True, "min_ram_mb": 999_999_999},
                {"route": "ollama", "local": True, "cooldown": "false", "min_ram_mb": 64},
            ],
            policy=pol,
            local_only=True,
        )
        self.assertEqual(exp["chosen"], "ollama")
        reasons = {r["route"]: r["reason"] for r in exp["rejected"]}
        self.assertEqual(reasons["gemini"], "not_allowed")
        self.assertEqual(reasons["groq"], "budget")
        self.assertEqual(reasons["cool_only"], "cooldown")
        self.assertEqual(reasons["bad_local"], "local_only")
        for key in ("bad_ram", "big_int_ram", "bool_ram", "neg_ram", "nan_ram"):
            self.assertEqual(reasons[key], "invalid_ram", key)
        self.assertEqual(reasons["huge_ram"], "low_ram")
        self.assertNotIn("sk-proj-secret1234567890", json.dumps(exp))

        # Secret route chosen + avail_mb is None branch
        with patch.object(outcomes, "system_memory", return_value=None):
            sec_exp = router.explain_route("t", "hi", candidates=[{"route": "sk-proj-secret1234567890", "local": True, "min_ram_mb": 999_999_999}])
        self.assertIsNone(sec_exp["available_ram_mb"])
        self.assertEqual(sec_exp["chosen"], "[credential hidden]")
        self.assertNotIn("sk-proj-secret1234567890", json.dumps(sec_exp))


class LeonTurfTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)
        self.mem = Memory(self.root / "leon.db")
        self.addCleanup(self.mem.close)

    def test_procedure_confidence_matching_and_sanitized_export(self):
        from zeno import procedures

        self.assertGreater(procedures.confidence(10, 0), procedures.confidence(1, 0))
        self.assertGreater(procedures.confidence(1, 0), procedures.confidence(1, 2))
        self.assertEqual(procedures.confidence(True, -5), 0.5)
        self.assertEqual(procedures.confidence(10**400, 0), 1.0)
        ws = procedures.workspace(self.mem)
        with self.mem._lock, self.mem.conn:
            self.mem.conn.execute(
                "INSERT INTO desktop_procedures(scope,workspace,app_version,revision,enabled,prior_label,"
                "failed_button,steps,report,last_approval,verified_at,successes,failures,task_type) "
                "VALUES(?,?,?,?,1,?,?,?,?,?,?,8,0,'windows.buttons')",
                ("s_hi", ws, "A" * 64, "r1", "Ready", "Export", json.dumps([["Refresh", "Done"]]), "r.md", 99, 1800000000.0),
            )
            self.mem.conn.execute(
                "INSERT INTO desktop_procedures(scope,workspace,app_version,revision,enabled,prior_label,"
                "failed_button,steps,report,last_approval,verified_at,successes,failures,task_type) "
                "VALUES(?,?,?,?,1,?,?,?,?,?,?,1,2,'windows.buttons')",
                ("s_lo", ws, "A" * 64, "r2", "Ready", "Export", json.dumps([["Retry sk-proj-secret1234567890", "Done"]]), "", 100, 1800000000.0),
            )
            self.mem.conn.execute(
                "INSERT INTO desktop_procedures(scope,workspace,app_version,revision,enabled,prior_label,"
                "failed_button,steps,report,last_approval,verified_at,successes,failures,task_type) "
                "VALUES(?,?,?,?,0,?,?,?,?,?,?,20,0,'windows.buttons')",
                ("s_off", ws, "A" * 64, "r3", "Ready", "Export", json.dumps([["Bad", "Done"]]), "", 101, 1800000000.0),
            )
            self.mem.conn.execute(
                "INSERT INTO desktop_procedures(scope,workspace,app_version,revision,enabled,prior_label,"
                "failed_button,steps,report,last_approval,verified_at,successes,failures,task_type) "
                "VALUES(?,?,?,?,1,?,?,?,?,?,?,50,0,'windows.buttons')",
                ("s_other", "other_ws", "A" * 64, "r4", "Ready", "Export", json.dumps([["Other", "Done"]]), "", 102, 1800000000.0),
            )
        ranked = procedures.match_candidates(self.mem, app_version="  aaaaaaaa  ", prior_label="Ready", failed_button="Export")
        self.assertEqual([r["app_version"] for r in ranked], ["AAAAAAAA", "AAAAAAAA"])
        self.assertGreater(ranked[0]["confidence"], ranked[1]["confidence"])

        exported = procedures.export_sanitized(self.mem)
        self.assertEqual(len(exported), 3)
        flat = json.dumps(exported)
        for forbidden in ("\"id\"", "\"report\"", "r.md", "last_approval", "revision", "scope", "workspace", "s_hi", "other_ws", "r1", "99", "100", "101", "sk-proj-secret1234567890"):
            self.assertNotIn(forbidden, flat)

    def test_tool_list_versions_and_verify_cases(self):
        from zeno import tool_builder

        v1 = tool_builder.builtin("double")
        v2 = tool_builder.builtin("triple")
        tool_builder.save_versioned(self.mem, "mult", v1)
        tool_builder.save_versioned(self.mem, "mult", v2)
        tool_builder.save_versioned(self.mem, "mult", v1)
        # Insert corrupt & other-workspace archived rows to verify isolation + safe rendering
        with self.mem._lock, self.mem.conn:
            self.mem.conn.execute(
                "INSERT INTO personal_tool_versions(workspace,name,version,spec) VALUES(?,?,?,?)",
                (self.mem.workspace_slug, "mult", 9, "{bad-json"),
            )
            self.mem.conn.execute(
                "INSERT INTO personal_tool_versions(workspace,name,version,spec) VALUES(?,?,?,?)",
                (self.mem.workspace_slug, "mult", 10, json.dumps({"spec": {"formula": "x/0"}, "input": "1", "expected": "0"})),
            )
            self.mem.conn.execute(
                "INSERT INTO personal_tool_versions(workspace,name,version,spec) VALUES(?,?,?,?)",
                (self.mem.workspace_slug + "-other", "mult", 11, json.dumps(v2)),
            )
        vers = tool_builder.list_versions(self.mem, "mult")
        self.assertEqual([v["version"] for v in vers], [10, 9, 2, 1])
        self.assertIn("invalid archived spec", vers[0]["summary"])
        self.assertIn("invalid archived spec", vers[1]["summary"])
        self.assertEqual(tool_builder.list_versions(self.mem, "bad/name!"), [])

        good = tool_builder.verify_cases(v1, [("2", "4"), ("5", "10"), ("0", "0")])
        self.assertTrue(good["passed"])
        self.assertEqual(good["total"], 3)
        bad = tool_builder.verify_cases(v2, [("2", "4"), ("sk-proj-secret1234567890", "10")])
        self.assertFalse(bad["passed"])
        self.assertEqual(len(bad["failures"]), 2)
        self.assertNotIn("sk-proj-secret1234567890", json.dumps(bad))
        empty_cases = tool_builder.verify_cases(v1, [])
        self.assertFalse(empty_cases["passed"])
        self.assertEqual(empty_cases["total"], 0)
        non_list_cases = tool_builder.verify_cases(v1, None)
        self.assertFalse(non_list_cases["passed"])
        self.assertEqual(non_list_cases["total"], 0)
        self.assertFalse(tool_builder.verify_cases(v1, ["bad-pair"])["passed"])
        self.assertFalse(tool_builder.verify_cases({"spec": {"formula": "x/0"}, "input": "1", "expected": "0"}, [("1", "1")])["passed"])
        too_many = tool_builder.verify_cases(v1, [("1", "2")] * 26)
        self.assertFalse(too_many["passed"])
        self.assertEqual(too_many["total"], 26)


class BrahmaEvoTurfTests(unittest.TestCase):
    def test_find_relocated_document_and_idempotent_plan_restore(self):
        from zeno import flowstate

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            old_doc = root / "sk-proj-secret1234567890.md"
            sub = root / "moved"
            sub.mkdir()
            new_doc = sub / "renamed_plan.md"
            payload = b"unique-project-doc-content-v1"
            new_doc.write_bytes(payload)
            digest = hashlib.sha256(payload).hexdigest()

            found = flowstate.find_relocated_document(str(old_doc), str(root), expected_sha256=digest.upper())
            self.assertEqual(found["status"], "found")
            self.assertEqual(Path(found["path"]).resolve(), new_doc.resolve())
            self.assertNotIn("sk-proj-secret1234567890", json.dumps(found))

            # max_files=1 stops before reaching moved/renamed_plan.md when another file sorts first
            (root / "000_first.txt").write_bytes(b"other")
            capped = flowstate.find_relocated_document(str(old_doc), str(root), expected_sha256=digest, max_files=1)
            self.assertEqual(capped["status"], "missing")
            self.assertNotIn("sk-proj-secret1234567890", json.dumps(capped))
            (root / "000_first.txt").unlink()

            # >1 MiB file rejected
            big = root / "big.bin"
            big_data = b"x" * 1_048_577
            big.write_bytes(big_data)
            big_res = flowstate.find_relocated_document(str(old_doc), str(root), expected_sha256=hashlib.sha256(big_data).hexdigest())
            self.assertEqual(big_res["status"], "missing")
            big.unlink()

            # Ambiguous duplicate hash masks saved_path too
            dup = root / "copy.md"
            dup.write_bytes(payload)
            ambig = flowstate.find_relocated_document(str(old_doc), str(root), expected_sha256=digest)
            self.assertEqual(ambig["status"], "ambiguous")
            self.assertNotIn("sk-proj-secret1234567890", json.dumps(ambig))
            dup.unlink()

            for bad_dir in (r"\/server/share\dir", r"  \\server\share\dir", r"\Windows\System32", r"C:rel"):
                bad_res = flowstate.find_relocated_document(str(old_doc), bad_dir, expected_sha256=digest)
                self.assertEqual(bad_res["status"], "missing")
                self.assertNotIn("sk-proj-secret1234567890", json.dumps(bad_res))
            bad_sha = flowstate.find_relocated_document(str(old_doc), str(root), expected_sha256="not-hex")
            self.assertEqual(bad_sha["status"], "missing")
            self.assertNotIn("sk-proj-secret1234567890", json.dumps(bad_sha))

            plain_old = root / "old_name.md"
            rec = {
                "folders": [str(root)],
                "apps": ["notepad"],
                "tabs": [
                    "https://alice:s3cr3t@example.org/app?token=abc",
                    "https://open.example/page",
                ],
                "documents": [str(plain_old)],
            }
            plan = flowstate.plan_restore(
                rec,
                existing_tabs=["https://open.example/page"],
                running_apps=["notepad"],
                signed_out_hosts=["example.org"],
                doc_hashes={str(plain_old): digest},
                search_dir=str(root),
            )
            plan2 = flowstate.plan_restore(
                rec,
                existing_tabs=["https://open.example/page"],
                running_apps=["notepad"],
                signed_out_hosts=["example.org"],
                doc_hashes={str(plain_old): digest},
                search_dir=str(root),
            )
            self.assertEqual(plan, plan2)
            flat = json.dumps(plan)
            for secret in ("s3cr3t", "alice", "token=abc"):
                self.assertNotIn(secret, flat)
            self.assertEqual(len(plan["skip_already_open"]), 2)
            self.assertEqual(len(plan["needs_signin"]), 1)
            self.assertEqual(len(plan["reopen"]), 1)
            self.assertEqual(len(plan["relocated_candidates"]), 1)
            self.assertEqual(plan["missing"], [])


class TorvisTurfTests(unittest.TestCase):
    def test_discover_controls_filters_and_flags_ambiguity_and_verifier_guards(self):
        from zeno import desktop_access, evidence_check

        for bad_hwnd in (0, -1, True, 2**63):
            self.assertFalse(desktop_access.discover_controls(bad_hwnd)["ok"])
        fake_buttons = {
            "ok": True,
            "pid": 42,
            "buttons": [
                {"name": "Export", "runtime_id": "1,2"},
                {"name": "Export", "runtime_id": "1,3"},
                {"name": "Cancel", "runtime_id": "1,4"},
                {"name": "Export Report", "runtime_id": "1,5"},
            ],
        }
        with patch.object(desktop_access, "buttons", return_value=fake_buttons):
            res = desktop_access.discover_controls(100, query="export", max_items=2)
            full_res = desktop_access.discover_controls(100, query="export", max_items=True)
            clamped_res = desktop_access.discover_controls(100, query="export", max_items=0)
        self.assertTrue(res["ok"])
        self.assertTrue(res["truncated"])
        self.assertEqual(len(res["controls"]), 2)
        self.assertTrue(all(c["ambiguous"] for c in res["controls"]))
        self.assertFalse(full_res["truncated"])
        self.assertEqual([c["runtime_id"] for c in full_res["controls"]], ["1,2", "1,3", "1,5"])
        self.assertFalse(full_res["controls"][2]["ambiguous"])
        self.assertEqual(len(clamped_res["controls"]), 1)

        # Redacted labels dropped via buttons()
        with patch.object(desktop_access, "_call", return_value={"ok": True, "pid": 42, "buttons": [{"name": "ok", "runtime_id": "1"}, {"name": "sk-proj-secret1234567890", "runtime_id": "2"}]}):
            clean = desktop_access.discover_controls(100)
        self.assertEqual([c["name"] for c in clean["controls"]], ["ok"])

        for ev_case in (
            {"file_fresh": {"path": "   ", "before_digest": "0" * 64}},
            {"file_fresh": {"path": Path(""), "before_digest": "0" * 64}},
            {"file_fresh": {"path": __file__, "base_dir": "   ", "before_digest": "0" * 64}},
            {"file_fresh": {"path": __file__, "base_dir": Path(""), "before_digest": "0" * 64}},
        ):
            self.assertFalse(evidence_check.verify_claim({"claimed": "done", "evidence": ev_case})["verified"])

        with localcontext() as ctx:
            ctx.prec = 4
            res_calc = evidence_check.verify_claim({"evidence": {"calculation": {"items": [{"qty": "12345.00", "unit_price": "1.00"}], "tax": "1.00", "claimed_total": "12346.00"}}})
            self.assertTrue(res_calc["verified"])
            self.assertEqual(ctx.prec, 4)
        self.assertGreaterEqual(getcontext().prec, 28)


class ExpandedBenchmarkTests(unittest.TestCase):
    def test_benchmark_100_covers_all_9_categories_honestly(self):
        from scripts import check_benchmark_100 as bench

        report = bench.run_suite()
        self.assertEqual(report["total"], 100)
        self.assertEqual(report["failed"], 0)
        self.assertEqual(report["verified"], 100, [c for c in report["cases"] if c["outcome"] != "verified"])
        self.assertEqual(report["untested"], 0)
        self.assertEqual(report["coverage"], 1.0)
        self.assertEqual(len({c["scenario"] for c in report["cases"]}), 100)
        cats_verified = {c["category"] for c in report["cases"] if c["outcome"] == "verified"}
        self.assertEqual(
            cats_verified,
            {"desktop", "learning", "capability", "routing", "business", "voice", "phone", "workspace", "verification"},
        )
        for comp in ("torvis", "openjarvis", "brahma_evo", "leon"):
            self.assertEqual(report["competitors"][comp], {"status": "not_run", "verified": None})


class WiringTests(unittest.TestCase):
    def test_chat_commands_and_diagnostics_endpoint(self):
        from types import SimpleNamespace
        from urllib.request import Request, urlopen
        from urllib.error import HTTPError
        from zeno import conversation, procedures, tool_builder
        from zeno.dashboard import serve_async

        with tempfile.TemporaryDirectory() as td:
            mem = Memory(Path(td) / "wire.db")
            try:
                ws = procedures.workspace(mem)
                with mem._lock, mem.conn:
                    mem.conn.execute(
                        "INSERT INTO desktop_procedures(scope,workspace,app_version,revision,enabled,prior_label,"
                        "failed_button,steps,report,last_approval,verified_at,successes,failures,task_type) "
                        "VALUES(?,?,?,?,1,?,?,?,?,?,?,4,0,'windows.buttons')",
                        ("w1", ws, "A" * 64, "r1", "Ready", "Export", json.dumps([["Run", "Done"]]), "r.md", 77, 1800000000.0),
                    )
                tool_builder.save_versioned(mem, "mult", tool_builder.builtin("double"))
                tool_builder.save_versioned(mem, "mult", tool_builder.builtin("triple"))
                brain = SimpleNamespace(memory=mem, busy=False, handle=lambda *a, **k: "ordinary-chat", chat=lambda *a, **k: "ordinary-chat")

                # Ordinary chat sentences must NOT be intercepted
                self.assertEqual(conversation.run_turn(brain, "find the unsubscribe button in my email", "dashboard")["reply"], "ordinary-chat")
                self.assertEqual(conversation.run_turn(brain, "show versions of python", "dashboard")["reply"], "ordinary-chat")
                self.assertEqual(conversation.run_turn(brain, "inspect shirt buttons in this photo", "dashboard")["reply"], "ordinary-chat")
                self.assertEqual(conversation.run_turn(brain, "discover the save button in Notepad, then click it", "dashboard")["reply"], "ordinary-chat")

                from zeno.providers import outcomes
                self.addCleanup(outcomes.clear)
                outcomes.clear()
                outcomes.record("chat", "r_alpha", "m1", "answered", 1000, 100, identity=outcomes.signature("r_alpha", "k1", "m1"), output_tokens=50, verified=True)
                outcomes.record("chat", "r_beta", "m2", "answered", 500, 50, identity=outcomes.signature("r_beta", "k2", "m2"), output_tokens=40, verified=True)

                r_mem = conversation.run_turn(brain, "system memory", "dashboard")
                self.assertIn("PC memory:", r_mem["reply"])
                self.assertIn("r_alpha", r_mem["reply"])
                self.assertIn("r_beta", r_mem["reply"])
                self.assertEqual(r_mem["spoken_reply"], "Diagnostics are shown on screen.")
                r_exp = conversation.run_turn(brain, "explain routing for refactor this python module sk-proj-secret1234567890", "dashboard")
                self.assertIn("coding", r_exp["reply"])
                self.assertNotIn("sk-proj-secret1234567890", r_exp["reply"])
                self.assertNotIn("sk-proj-secret1234567890", r_exp["spoken_reply"])
                r_fix = conversation.run_turn(brain, "export learned fixes", "dashboard")
                self.assertNotIn("last_approval", r_fix["reply"])
                self.assertNotIn("revision", r_fix["reply"])
                self.assertEqual(r_fix["status"], "done")
                exported = Path(r_fix["reply"].split(" at ", 1)[1])
                self.assertEqual(exported.parent, Path(td).resolve() / "exports")
                self.assertEqual(json.loads(exported.read_text("utf8"))[0]["task_type"], "windows.buttons")
                self.assertNotIn("{", r_fix["spoken_reply"])
                r_ver = conversation.run_turn(brain, "show tool versions for mult", "dashboard")
                self.assertIn("v1", r_ver["reply"])
                self.assertEqual(conversation.run_turn(brain, "show tool versions for missing", "dashboard")["status"], "clarify")

                from zeno import desktop_access
                with (
                    patch.object(desktop_access, "windows", return_value={"ok": True, "windows": [{"hwnd": 100, "title": "Demo App"}, {"title": "MissingHwnd"}]}),
                    patch.object(desktop_access, "buttons", return_value={"ok": True, "pid": 1, "buttons": [{"name": "Export", "runtime_id": "1"}, {"name": "Export", "runtime_id": "2"}, {"name": "Save", "runtime_id": "3"}]}),
                ):
                    r_btn = conversation.run_turn(brain, "inspect the export button in Demo App", "dashboard")
                    r_all = conversation.run_turn(brain, "discover the buttons in Demo App", "dashboard")
                    r_none = conversation.run_turn(brain, "discover buttons in MissingApp", "dashboard")
                self.assertIn("ambiguous duplicate", r_btn["reply"])
                self.assertNotIn("ambiguous", r_btn["spoken_reply"])
                self.assertIn("Save", r_all["reply"])
                self.assertIn("No open window matched", r_none["reply"])
                with patch.object(desktop_access, "windows", return_value={"ok": True, "windows": [{"hwnd": 1, "title": "Demo"}, {"hwnd": 2, "title": "Demo"}]}):
                    r_dup = conversation.run_turn(brain, "discover buttons in Demo", "dashboard")
                self.assertIn("2 open windows", r_dup["reply"])
                with patch.object(desktop_access, "windows", return_value={"ok": False, "detail": "no UIA"}):
                    r_fail = conversation.run_turn(brain, "discover buttons in Demo", "dashboard")
                self.assertEqual(r_fail["status"], "failed")
                self.assertEqual([t["reply"] for t in mem.recent_turns()], ["ordinary-chat"] * 4)

                srv = serve_async(brain, port=0)
                try:
                    base = f"http://127.0.0.1:{srv.server_port}"
                    with self.assertRaises(HTTPError) as ctx:
                        urlopen(base + "/api/diagnostics", timeout=5)
                    self.assertEqual(ctx.exception.code, 401)
                    with self.assertRaises(HTTPError) as ctx_bad_tok:
                        urlopen(Request(base + "/api/diagnostics", headers={"X-Zeno-Token": "wrong"}), timeout=5)
                    self.assertEqual(ctx_bad_tok.exception.code, 401)
                    import re
                    with urlopen(base + "/", timeout=5) as home:
                        page = home.read().decode("utf-8")
                    token = re.search(r'name="zeno-token" content="([0-9a-f]+)"', page).group(1)
                    with self.assertRaises(HTTPError) as ctx_origin:
                        urlopen(Request(base + "/api/diagnostics", headers={"X-Zeno-Token": token, "Origin": "https://evil.example"}), timeout=5)
                    self.assertEqual(ctx_origin.exception.code, 403)
                    with self.assertRaises(HTTPError) as ctx_host:
                        urlopen(Request(base + "/api/diagnostics", headers={"X-Zeno-Token": token, "Host": "evil.example"}), timeout=5)
                    self.assertEqual(ctx_host.exception.code, 403)
                    req = Request(base + "/api/diagnostics", headers={"X-Zeno-Token": token})
                    with urlopen(req, timeout=5) as resp:
                        data = json.loads(resp.read().decode("utf-8"))
                    self.assertIn("memory", data)
                    self.assertIn("routing", data)
                    self.assertEqual(len(data["procedures_export"]), 1)
                    self.assertEqual(
                        set(data["procedures_export"][0].keys()),
                        {"task_type", "app_version", "enabled", "successes", "failures", "confidence", "prior_label", "failed_button", "steps"},
                    )
                finally:
                    srv.shutdown()
                    srv.server_close()
            finally:
                mem.close()


if __name__ == "__main__":
    unittest.main()
