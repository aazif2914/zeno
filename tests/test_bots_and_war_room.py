"""Tests for per-agent deployable worker bots and the live Boss War Room."""
from __future__ import annotations

import json
import tempfile
import unittest
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from unittest.mock import patch

from zeno import agent_bots, team_room
from zeno.brain import Brain
from zeno.dashboard import serve_async
from zeno.memory import Memory


class TestAgentBots(unittest.TestCase):
    def test_overlapping_runs_preserve_each_result(self):
        with tempfile.TemporaryDirectory() as td, ThreadPoolExecutor(max_workers=2) as pool:
            directory = Path(td)
            first = agent_bots.deploy_bot("marketer", "First", "Draft A", data_dir=directory)
            second = agent_bots.deploy_bot("marketer", "Second", "Draft B", data_dir=directory)
            entered, release = Event(), Event()

            def first_model(*_):
                entered.set()
                self.assertTrue(release.wait(5))
                return "First draft"

            first_run = pool.submit(agent_bots.run_bot, first["id"], llm_fn=first_model, data_dir=directory)
            try:
                self.assertTrue(entered.wait(5))
                with self.assertRaisesRegex(ValueError, "already running"):
                    agent_bots.run_bot(first["id"], llm_fn=lambda *_: "duplicate", data_dir=directory)
                second_run = pool.submit(agent_bots.run_bot, second["id"],
                                         llm_fn=lambda *_: "Second draft", data_dir=directory)
                self.assertTrue(second_run.result(timeout=5)["ok"])
            finally:
                release.set()
            self.assertTrue(first_run.result(timeout=5)["ok"])
            saved = agent_bots.list_bots(data_dir=directory)
            self.assertEqual([(bot["status"], bot["runs_count"], bot["last_output"]) for bot in saved],
                             [("done", 1, "First draft"), ("done", 1, "Second draft")])

    def test_default_workers_are_virtual_persistent_and_respect_pause(self):
        from zeno.agents import AGENT_BY_ID, set_agent_enabled
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            defaults = agent_bots.bots_summary(data_dir=d)["starters"]
            self.assertEqual({b["agent_id"] for b in defaults}, set(AGENT_BY_ID))
            self.assertFalse((d / "agent_bots.json").exists())
            for worker in defaults:
                result = agent_bots.run_bot(worker["id"], "sample",
                    llm_fn=lambda prompt, system: "Offline draft" if "sample" in prompt else "", data_dir=d)
                self.assertTrue(result["ok"])
            extra = agent_bots.deploy_bot("trader", "Extra", "Review sample", data_dir=d)
            self.assertEqual(agent_bots.list_bots(data_dir=d), [extra])
            self.assertTrue(all(b["runs_count"] == 1 for b in agent_bots.bots_summary(data_dir=d)["starters"]))
            agent_bots.toggle_bot("starter-trader", False, data_dir=d)
            with self.assertRaises(ValueError):
                agent_bots.run_bot("starter-trader", llm_fn=lambda *_: "blocked", data_dir=d)
            set_agent_enabled("trader", False, data_dir=d)
            with self.assertRaises(ValueError):
                agent_bots.run_bot(extra["id"], llm_fn=lambda *_: "blocked", data_dir=d)

    def test_deploy_toggle_run_delete_and_restore(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            bot = agent_bots.deploy_bot(
                "marketer",
                "Reel Hook Bot",
                "Draft 3 hooks for our new launch.",
                data_dir=d,
            )
            self.assertEqual(bot["agent_id"], "marketer")
            self.assertEqual(bot["status"], "idle")

            summary = agent_bots.bots_summary(data_dir=d)
            self.assertEqual(summary["total"], 1)
            self.assertEqual(summary["by_agent"]["marketer"], 1)

            # Pause blocks execution honestly.
            paused = agent_bots.toggle_bot(bot["id"], False, data_dir=d)
            self.assertEqual(paused["status"], "stopped")
            with self.assertRaises(ValueError):
                agent_bots.run_bot(bot["id"], llm_fn=lambda p, s: "nope", data_dir=d)

            # Resume and run with mock LLM.
            agent_bots.toggle_bot(bot["id"], True, data_dir=d)
            seen = {}

            def fake_llm(prompt, system):
                seen["prompt"] = prompt
                seen["system"] = system
                return "1. Stop scrolling — here's the real margin math."

            ran = agent_bots.run_bot(bot["id"], "Summer serum", llm_fn=fake_llm, data_dir=d)
            self.assertTrue(ran["ok"])
            self.assertEqual(ran["bot"]["status"], "done")
            self.assertEqual(ran["bot"]["runs_count"], 1)
            self.assertIn("Marketer", seen["system"])
            self.assertIn("Summer serum", seen["prompt"])

            # Delete + Undo restore.
            removed = agent_bots.delete_bot(bot["id"], data_dir=d)
            self.assertEqual(agent_bots.bots_summary(data_dir=d)["total"], 0)
            agent_bots.restore_bot(removed, data_dir=d)
            self.assertEqual(agent_bots.bots_summary(data_dir=d)["total"], 1)

    def test_invalid_parent_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(ValueError):
                agent_bots.deploy_bot("not_an_agent", "Ghost", "Do stuff", data_dir=Path(td))


class TestTeamWarRoom(unittest.TestCase):
    def test_round1_round2_debate_synthesis_and_reply(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            calls = []

            def fake_llm(prompt, system):
                calls.append((prompt, system))
                if "Chief of Staff" in system:
                    return (
                        "Clear plan for you, Boss: test organic reels for 48 hours before paid spend.\n"
                        '```json\n[{"agent_id": "marketer", "name": "Reel Test Bot", "task_prompt": "Draft 3 organic test reels."}]\n```'
                    )
                if "debating live" in system:
                    return "Building on round one, Boss — testing organic first cuts downside risk in half."
                return "Boss, let's protect margins first before scaling traffic."

            res = team_room.run_team_discussion(
                "Should we launch paid Instagram ads on a ₹1,499 serum this week?",
                agent_ids=["marketer", "sales", "critic"],
                llm_fn=fake_llm,
                data_dir=d,
            )
            self.assertTrue(res["ok"])
            thread = res["thread"]
            rounds = {m["round"] for m in thread["messages"]}
            self.assertEqual(rounds, {0, 1, 2, 3})
            self.assertEqual(len(thread["suggested_bots"]), 1)
            self.assertEqual(thread["suggested_bots"][0]["agent_id"], "marketer")

            # Boss follow-up reply continues same thread.
            rep = team_room.run_team_discussion(
                "Agreed — organic reels first.",
                thread_id=thread["id"],
                llm_fn=fake_llm,
                data_dir=d,
            )
            self.assertTrue(rep["ok"])
            self.assertEqual(rep["thread"]["id"], thread["id"])
            self.assertGreater(len(rep["thread"]["messages"]), len(thread["messages"]))

    def test_offline_failure_never_fakes_team_replies(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            res = team_room.run_team_discussion(
                "Test failure",
                agent_ids=["marketer", "critic"],
                llm_fn=lambda p, s: "",
                data_dir=d,
            )
            self.assertFalse(res["ok"])
            self.assertEqual(team_room.get_overview(data_dir=d)["threads"], [])


class TestDashboardBotAndWarRoomAPIs(unittest.TestCase):
    def test_bots_and_team_room_endpoints(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            d = Path(td)
            mem = Memory(d / "zeno.db")
            br = Brain(mem)
            server = serve_async(br, port=0)
            try:
                base = f"http://127.0.0.1:{server.server_port}"
                html = urllib.request.urlopen(base + "/").read().decode("utf-8")
                self.assertIn('id="room-warroom"', html)
                self.assertIn('id="team-deploy-btn"', html)
                self.assertIn('id="bot-modal-backdrop"', html)
                token = html.split('name="zeno-token" content="', 1)[1].split('"', 1)[0]

                with patch.object(agent_bots, "_store_path", return_value=d / "agent_bots.json"), \
                     patch.object(team_room, "_store_path", return_value=d / "team_room.json"):
                    def post(ep, payload):
                        req = urllib.request.Request(
                            base + ep,
                            data=json.dumps(payload).encode("utf-8"),
                            headers={"X-Zeno-Token": token, "Content-Type": "application/json"},
                        )
                        return json.loads(urllib.request.urlopen(req).read().decode("utf-8"))

                    dep = post("/api/bots", {"action": "deploy", "agent_id": "sales", "name": "Follow-Up Bot", "task_prompt": "Draft follow-ups"})
                    self.assertTrue(dep["ok"])
                    self.assertEqual(dep["summary"]["total"], 1)

                    got = json.loads(urllib.request.urlopen(urllib.request.Request(base + "/api/bots", headers={"X-Zeno-Token": token})).read().decode("utf-8"))
                    self.assertEqual(got["total"], 1)

                    ov = json.loads(urllib.request.urlopen(urllib.request.Request(base + "/api/team-room", headers={"X-Zeno-Token": token})).read().decode("utf-8"))
                    self.assertTrue(ov["ok"])
            finally:
                server.shutdown()
                server.server_close()
                br.second_brain.close()
                mem.close()


class TestCustomAgents(unittest.TestCase):
    def test_add_toggle_delete_restore_and_deploy_bot_under_custom(self):
        from zeno import custom_agents

        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            ag = custom_agents.add_custom_agent(
                "Legal Reviewer",
                "Check NDAs and contract risk clauses.",
                department="central",
                color="#ff9f6e",
                data_dir=d,
            )
            self.assertTrue(ag["id"].startswith("custom-"))
            self.assertTrue(ag["show_orb"])
            self.assertEqual(len(custom_agents.list_custom_agents(data_dir=d)), 1)

            # Deploy a worker bot under the custom agent!
            with patch.object(custom_agents, "_store_path", return_value=d / "custom_agents.json"):
                bot = agent_bots.deploy_bot(ag["id"], "NDA Clause Bot", "Flag indemnity clauses.", data_dir=d)
                self.assertEqual(bot["agent_id"], ag["id"])
                # Picked in War Room automatically via cues!
                picked = team_room.pick_team("Review this NDA contract clause", data_dir=d)
                self.assertIn(ag["id"], picked)

            # Toggle, delete, and undo restore.
            off = custom_agents.toggle_custom_agent(ag["id"], False, data_dir=d)
            self.assertFalse(off["enabled"])
            rem = custom_agents.delete_custom_agent(ag["id"], data_dir=d)
            self.assertEqual(len(custom_agents.list_custom_agents(data_dir=d)), 0)
            custom_agents.restore_custom_agent(rem, data_dir=d)
            self.assertEqual(len(custom_agents.list_custom_agents(data_dir=d)), 1)


if __name__ == "__main__":
    unittest.main()
