"""Phase A–J tests: pure logic + brain commands (heavy effects mocked)."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from zeno import (commerce2, devtools, ears, hands, hardware,
                      network_guard, perception, web_tasks, workstation)


class TestWorkstation(unittest.TestCase):
    def test_parse_duration(self):
        self.assertEqual(workstation.parse_duration("10m"), 600)
        self.assertEqual(workstation.parse_duration("1h30m"), 5400)
        self.assertEqual(workstation.parse_duration("45s"), 45)
        self.assertIsNone(workstation.parse_duration("soon"))

    def test_reminders_roundtrip(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            with mock.patch.object(workstation, "REMINDERS_FILE", Path(td) / "r.json"):
                item = workstation.add_reminder("stretch", 0)
                due = workstation.due_reminders()
                self.assertEqual(len(due), 1)
                workstation.mark_reminders_done(due)
                self.assertEqual(workstation.due_reminders(), [])
                self.assertEqual(item["text"], "stretch")

    def test_trash_refuses_home(self):
        r = workstation.move_to_trash(str(Path.home()))
        self.assertFalse(r["ok"])

    def test_weather_parse_mocked(self):
        class R:
            status_code = 200
            def raise_for_status(self): pass
            def json(self):
                return {"results": [{"latitude": 1, "longitude": 2, "name": "X"}]}

        class R2:
            status_code = 200
            def raise_for_status(self): pass
            def json(self):
                return {"current_weather": {"temperature": 29.5, "windspeed": 12,
                                            "weathercode": 0}}
        calls = iter([R(), R2()])
        with mock.patch("requests.get", side_effect=lambda *a, **k: next(calls)):
            w = workstation.weather("Xville")
        self.assertTrue(w["ok"])
        self.assertEqual(w["temp_c"], 29.5)


class TestEars(unittest.TestCase):
    def test_wake_word(self):
        self.assertTrue(ears.contains_wake_word("Hey Zeno, status"))
        self.assertTrue(ears.contains_wake_word("aurellius wake up"))
        self.assertFalse(ears.contains_wake_word("hello there"))

    def test_hindi_detection(self):
        self.assertTrue(ears.looks_hindi("नमस्ते बॉस"))
        self.assertFalse(ears.looks_hindi("hello boss"))

    def test_reco_output_cleaning(self):
        raw = "WARNING: culture en-US unavailable, using default\nopen notepad please"
        self.assertEqual(ears._clean_reco_output(raw), "open notepad please")
        self.assertEqual(ears._clean_reco_output("__NO_SPEECH__"), "__NO_SPEECH__")


class TestHandsAndWeb(unittest.TestCase):
    def test_parse_macro_steps(self):
        steps = hands.parse_macro_steps("open_url https://x.test ; wait 2 ; type hello there ; key enter")
        self.assertEqual([s["do"] for s in steps],
                         ["open_url", "wait", "type", "key"])
        self.assertEqual(steps[2]["text"], "hello there")

    def test_perform_without_pyautogui_is_honest(self):
        with mock.patch.object(hands, "_pyautogui", return_value=None):
            r = hands.perform({"do": "click", "x": 1, "y": 2})
        self.assertFalse(r["ok"])
        self.assertIn("not installed", r["detail"])

    def test_web_parse_steps(self):
        steps = web_tasks.parse_steps("goto https://x.test ; fill #q shoes ; extract")
        self.assertEqual([s["do"] for s in steps], ["goto", "fill", "extract_text"])
        self.assertEqual(steps[1]["text"], "shoes")

    def test_extract_text_strips_scripts(self):
        got = web_tasks.extract_text(
            "<html><title>Hi</title><script>evil()</script><body><p>Real text</p></body></html>")
        self.assertEqual(got["title"], "Hi")
        self.assertIn("Real text", got["text"])
        self.assertNotIn("evil", got["text"])


class TestPerception(unittest.TestCase):
    def test_motion_score(self):
        from PIL import Image
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            a = Path(td) / "a.png"; b = Path(td) / "b.png"; c = Path(td) / "c.png"
            Image.new("L", (32, 32), 0).save(a)
            Image.new("L", (32, 32), 0).save(b)
            Image.new("L", (32, 32), 255).save(c)
            self.assertEqual(perception.motion_score(a, b), 0.0)
            self.assertGreater(perception.motion_score(a, c), 200)


class TestCommerce2(unittest.TestCase):
    def test_ad_plan_math(self):
        r = commerce2.ad_plan(100, 0.5, 2.0)
        self.assertEqual(r["est_clicks"], 200)
        self.assertEqual(r["est_impressions"], 10000)

    def test_site_forge_writes_page(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            with mock.patch.object(commerce2, "SITES_DIR", Path(td)):
                r = commerce2.forge_site("Cool Widget", ["Widget fits M4 bolts"], 19.99)
            page = Path(r["path"]).read_text(encoding="utf-8")
            self.assertIn("Cool Widget", page)
            self.assertIn("19.99", page)
            self.assertIn("M4 bolts", page)

    def test_supplier_vault(self):
        from zeno.memory import Memory
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            m = Memory(Path(td) / "m.db")
            commerce2.supplier_add(m, "Acme", "a@x.test", "Net30")
            rows = commerce2.supplier_list(m)
            self.assertEqual(len(rows), 1)
            self.assertIn("Acme", rows[0]["detail"])
            m.close()

    def test_paper_trading_math(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            with mock.patch.object(commerce2, "PAPER_FILE", Path(td) / "p.json"):
                self.assertTrue(commerce2.paper_trade("ACME", 10, 100)["ok"])
                self.assertTrue(commerce2.paper_trade("ACME", 4, 120, "sell")["ok"])
                pf = commerce2.paper_portfolio()
                self.assertEqual(pf["cash"], 10000 - 1000 + 480)
                self.assertEqual(pf["positions"][0]["qty"], 6)
                self.assertEqual(pf["positions"][0]["pnl"], 120)


class TestNetworkGuard(unittest.TestCase):
    def test_parse_arp(self):
        text = ("  192.168.1.1  aa-bb-cc-dd-ee-ff  dynamic\n"
                "  192.168.1.5  11:22:33:44:55:66  dynamic\n garbage")
        got = network_guard.parse_arp(text)
        self.assertEqual(len(got), 2)
        self.assertEqual(got[0]["ip"], "192.168.1.1")

    def test_parse_listeners(self):
        text = " TCP 0.0.0.0:8765 0.0.0.0:0 LISTENING 1234\n TCP 0.0.0.0:80 0.0.0.0:0 LISTENING 99"
        got = network_guard.parse_listeners(text)
        self.assertEqual([g["port"] for g in got], ["8765", "80"])

    def test_vault_roundtrip(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            with mock.patch.object(network_guard, "PIN_FILE", Path(td) / "pin.json"):
                self.assertTrue(network_guard.vault_set("0420")["ok"])
                self.assertTrue(network_guard.vault_verify("0420"))
                self.assertFalse(network_guard.vault_verify("9999"))


class TestHardware(unittest.TestCase):
    def test_mission_math(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            with mock.patch.object(hardware, "MISSIONS_FILE", Path(td) / "m.json"):
                r = hardware.plan_mission("test", [(13.0, 80.0), (13.01, 80.0)])
                self.assertTrue(r["ok"])
                self.assertGreater(r["distance_m"], 1000)  # ~1.1 km per 0.01° lat
                sim = hardware.simulate_mission("test")
                self.assertTrue(sim["simulated"])

    def test_airspace_honest(self):
        r = hardware.airspace_checklist(13.0, 80.0)
        self.assertIn("unknown", r["status"])


class TestDevtools(unittest.TestCase):
    def test_flight_link(self):
        r = devtools.flight_search("MAA", "DXB", "2026-12-20")
        self.assertIn("MAA", r["url"])
        self.assertIn("DXB", r["url"])

    @unittest.skipUnless(shutil.which("git"), "Git is not installed")
    def test_git_check_includes_branch_and_status(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as root:
            subprocess.run(["git", "init", "--initial-branch=main", root],
                           check=True, capture_output=True)
            subprocess.run(["git", "-C", root, "-c", "user.name=Zeno Test", "-c",
                            "user.email=zeno@example.test", "-c", "commit.gpgsign=false",
                            "commit", "--allow-empty", "-m", "Initial commit"],
                           check=True, capture_output=True)
            result = devtools.git_check(root)
            self.assertTrue(result["ok"])
            self.assertEqual(result["branch"], "main")


class TestBrainPhases(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        from zeno.brain import Brain
        from zeno.memory import Memory
        self.brain = Brain(Memory(Path(self.tmp.name) / "p.db"))

    def tearDown(self):
        self.brain.memory.close()
        self.tmp.cleanup()

    def test_system_and_weather_commands(self):
        out = self.brain.handle("system status")
        self.assertIn("System, Boss", out)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            with mock.patch.object(workstation, "REMINDERS_FILE", Path(td) / "r.json"):
                out = self.brain.handle("remind 10m | stretch")
                self.assertIn("Reminder set", out)
                out = self.brain.handle("reminders")
                self.assertIn("stretch", out)

    def test_macro_create_and_run_gated(self):
        from zeno import hands
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            with mock.patch.object(hands, "MACROS_FILE", Path(td) / "macros.json"):
                out = self.brain.handle("macro create greet | type hello ; key enter")
                self.assertIn("saved", out)
                out = self.brain.handle("macro run greet")
                self.assertIn("Approval #", out)
                aid = self.brain.memory.pending_approvals()[0]["id"]
                with mock.patch("zeno.hands.perform", return_value={"ok": True, "detail": "done"}):
                    out = self.brain.handle(f"approve {aid}")
                self.assertIn("Macro:", out)

    def test_click_gated(self):
        out = self.brain.handle("click 100 200")
        self.assertIn("Approval #", out)
        self.assertEqual(self.brain.memory.pending_approvals()[0]["kind"],
                         "desktop_control")

    def test_paper_and_vault_commands(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            with mock.patch.object(commerce2, "PAPER_FILE", Path(td) / "p.json"), \
                 mock.patch.object(network_guard, "PIN_FILE", Path(td) / "pin.json"):
                out = self.brain.handle("paper buy ACME 5 100")
                self.assertIn("Paper buy done", out)
                out = self.brain.handle("paper portfolio")
                self.assertIn("ACME", out)
                out = self.brain.handle("vault set 1234")
                self.assertIn("PIN entry is disabled", out)
                out = self.brain.handle("vault unlock 0000")
                self.assertIn("PIN entry is disabled", out)
                self.assertFalse((Path(td) / "pin.json").exists())

    def test_supplier_and_proactive_commands(self):
        self.brain.handle("supplier add Acme | a@x.test | Net30")
        out = self.brain.handle("supplier list")
        self.assertIn("Acme", out)
        out = self.brain.handle("proactive")
        self.assertIn("Proactive check", out)

    def test_dev_task_gated(self):
        with mock.patch("zeno.config.autonomy_allows", return_value=False):
            out = self.brain.handle("dev task add a docstring")
        self.assertIn("Approval #", out)
        self.assertEqual(self.brain.memory.pending_approvals()[0]["kind"], "dev_task")


class TestTierUpgrades(unittest.TestCase):
    def test_schedule_parsing(self):
        from zeno.automation import parse_schedule
        r = parse_schedule("every morning briefing")
        self.assertEqual(r["every_seconds"], 86400)
        r2 = parse_schedule("every 2 hours run watchers")
        self.assertEqual(r2["every_seconds"], 7200)
        self.assertEqual(r2["command"], "run watchers")
        self.assertIsNone(parse_schedule("whenever you feel like it"))

    def test_weekly_schedule_is_due_only_on_its_local_weekday(self):
        from datetime import datetime
        from zeno.automation import add_schedule
        from zeno.memory import Memory

        with tempfile.TemporaryDirectory() as td:
            database = Path(td) / "schedule.db"
            memory = Memory(database)
            schedule = add_schedule(memory, "every monday at 9am briefing")
            self.assertTrue(schedule["ok"])
            memory.close()
            memory = Memory(database)
            try:
                self.assertEqual(memory.due_jobs(datetime(2026, 12, 28, 8, 59).timestamp()), [])
                due = memory.due_jobs(datetime(2026, 12, 28, 9).timestamp())
                self.assertEqual([job["id"] for job in due], [schedule["job_id"]])
                self.assertEqual(memory.due_jobs(datetime(2026, 12, 29, 10).timestamp()), [])
            finally:
                memory.close()

    def test_rule_price_below(self):
        from zeno.automation import _price_below
        from zeno.memory import Memory
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            m = Memory(Path(td) / "r.db")
            m.remember("competitor price 42.50 for WidgetPro", source="https://x.test/p")
            self.assertTrue(_price_below(m, "WidgetPro", 50))
            self.assertFalse(_price_below(m, "WidgetPro", 40))
            m.close()

    def test_consolidate_and_purge(self):
        from zeno.automation import consolidate_memory
        from zeno.memory import Memory
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            m = Memory(Path(td) / "c.db")
            for i in range(7):
                m.remember(f"fact number {i} about widgets and shipping logistics details",
                           source="test", topic="widgets")
            r = consolidate_memory(m)
            self.assertGreaterEqual(r["summaries"], 1)
            by_src = m.facts_by_source()
            self.assertTrue(any(r2["source"] == "consolidation" for r2 in by_src))
            n = m.purge_facts(topic="widgets")
            self.assertGreaterEqual(n, 7)
            m.close()

    def test_roman_hindi_and_tanglish(self):
        self.assertTrue(ears.looks_hindi("boss ye kya hai mujhe nahi pata"))
        self.assertTrue(ears.looks_tanglish("epdi iruka machi super"))
        self.assertFalse(ears.looks_hindi("the quick brown fox jumps"))

    def test_companion_markup(self):
        from zeno.dashboard import PAGE
        self.assertIn('id="presence-core"', PAGE)
        self.assertIn('id="speak-now"', PAGE)
        self.assertIn('id="clear-history"', PAGE)
        self.assertIn("github.com/aazif2914/zeno", PAGE)
        # Regression: a literal newline inside a JS single-quoted join() killed
        # the whole page script once (Python \n escaping). Runtime PAGE must
        # never contain a raw newline inside join('...').
        self.assertNotIn("join('" + chr(10) + "')", PAGE)

    def test_brain_tier_commands(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            from zeno.brain import Brain
            from zeno.memory import Memory
            brain = Brain(Memory(Path(td) / "t.db"))
            with mock.patch.object(automation_mod, "RULES_FILE", Path(td) / "rules.json"):
                out = brain.handle("when price below 50 for Widget then proactive")
                self.assertIn("Rule saved", out)
                out = brain.handle("rules")
                self.assertIn("Widget", out)
            out = brain.handle("schedule every morning briefing")
            self.assertIn("Schedule set", out)
            out = brain.handle("privacy")
            self.assertTrue("store" in out or "empty" in out)
            brain.memory.close()


automation_mod = None
try:
    from zeno import automation as automation_mod  # noqa: E402
except Exception:  # pragma: no cover
    automation_mod = None


if __name__ == "__main__":
    unittest.main()
