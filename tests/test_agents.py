"""Agent Army regressions: registry, orchestration, gating, critic/evolver."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.request import urlopen

from zeno.actions import ActionResult
from zeno.agents import AGENTS, AGENT_BY_ID, DEPARTMENTS, DEPARTMENT_BY_ID, agents_by_department
from zeno.brain import Brain
from zeno.dashboard import serve_async
from zeno.memory import Memory
from zeno.orchestrator import agent_status, build_plan, run_objective


class RegistryTests(unittest.TestCase):
    def test_twelve_agents_six_departments_plus_central(self):
        self.assertEqual(len(AGENTS), 13)
        self.assertEqual(len({a.id for a in AGENTS}), 13)
        ops = [d for d in DEPARTMENTS if d.id != "central"]
        self.assertEqual([d.name for d in ops],
                         ["Trading Desk", "Content Studio", "Business Ops",
                          "Software Dev", "Research & Intel", "Growth Engine", "School Desk"])
        for agent in AGENTS:
            self.assertIn(agent.department, DEPARTMENT_BY_ID)
        self.assertEqual({a.name for a in agents_by_department("central")},
                         {"Memory", "Critic", "Evolver", "Guardian"})


class OrchestratorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.memory = Memory(Path(self.temp.name) / "army.db")
        self.brain = Mock(memory=self.memory)
        self.brain.handle.return_value = "done"

    def tearDown(self):
        self.memory.close()
        self.temp.cleanup()

    def test_plan_routes_research_and_listing(self):
        plan = build_plan("research competitors and draft a listing for Widget")
        agents = {t["agent_id"] for t in plan}
        self.assertIn("researcher", agents)
        self.assertIn("creator", agents)
        self.assertEqual(plan[0]["agent_id"], "memory")  # context first
        self.assertEqual(plan[-1]["agent_id"], "evolver")

    def test_plan_trading_is_simulation_only(self):
        plan = build_plan("test a trading strategy for BTC")
        trader = [t for t in plan if t["agent_id"] == "trader"]
        self.assertEqual(len(trader), 1)
        self.assertEqual(trader[0]["command"], "paper portfolio")
        self.assertEqual(trader[0]["kind"], "auto")

    def test_run_executes_tasks_and_audits_agents(self):
        self.brain.handle.return_value = "Store has 0 open orders."
        report = run_objective(self.brain, "check the store status today")
        self.assertIn("Objective:", report)
        self.assertIn("Operator", report)
        self.assertIn("done", report)
        called = [c.args[0] for c in self.brain.handle.call_args_list]
        self.assertIn("store status", called)
        audit = self.memory.recent_audit(limit=100)
        self.assertTrue(any(r["actor"] == "operator" and r["action"] == "run" for r in audit))
        self.assertTrue(any(r["actor"] == "critic" for r in audit))
        self.assertTrue(self.memory.recall("Objective", limit=5))

    def test_publish_step_is_queued_not_executed(self):
        with patch("zeno.orchestrator.autonomy_allows", return_value=False):
            report = run_objective(self.brain, "publish a promo post to Instagram for Widget")
        pending = self.memory.pending_approvals()
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["kind"], "post_social")
        self.assertIn("Summary:", report)
        self.assertIn("queued", report)
        payload = json.loads(pending[0]["payload"])
        self.assertIn("context", payload)
        called = [c.args[0] for c in self.brain.handle.call_args_list if c.args]
        self.assertFalse(any("instagram post" in c for c in called))

    def test_failed_tasks_feed_critic_and_evolver(self):
        self.brain.handle.side_effect = RuntimeError("boom")
        report = run_objective(self.brain, "check the store status today")
        self.assertIn("failed", report)
        improvements = self.memory.recall("fallback", limit=10)
        self.assertTrue(any(f["source"] == "evolver" for f in improvements))

    def test_dry_run_executes_nothing(self):
        for planner in ("auto", "llm"):
            with self.subTest(planner=planner), \
                 patch("zeno.orchestrator.load_settings", return_value={"planner": planner}), \
                 patch("zeno.config.resolve_key", return_value="fixture"), \
                 patch("zeno.providers.router.call_brain") as model:
                report = run_objective(self.brain, "research competitors", execute=False)
                model.assert_not_called()
                self.brain.handle.assert_not_called()
                self.assertIn("Live web research", report)
                self.assertIn("dry run", report)

    def test_summary_counts_partial_steps(self):
        self.brain.handle.side_effect = lambda command: (
            ActionResult("PNG slides only", "partial") if command.startswith("promo reel ") else "Inputs ready."
        )
        with patch("zeno.orchestrator.load_settings", return_value={"planner": "keyword"}):
            report = run_objective(self.brain, "make a promo reel for Widget")
        self.assertIn("1 partial", report.split("Run results:")[0])
        self.assertIn("PNG slides only", report)

    def test_agent_status_reflects_audit(self):
        run_objective(self.brain, "check the store status today")
        status = agent_status(self.memory)
        ops = next(d for d in status["departments"] if d["id"] == "ops")
        operator = next(a for a in ops["agents"] if a["id"] == "operator")
        self.assertGreaterEqual(operator["runs"], 1)
        self.assertEqual(operator["status"], "active")
        trader = status["departments"][0]["agents"][0]
        self.assertEqual((trader["id"], trader["status"]), ("trader", "idle"))


class BrainRoutingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.brain = Brain(Memory(Path(self.temp.name) / "brain.db"))

    def tearDown(self):
        self.brain.memory.close()
        self.temp.cleanup()

    def test_agents_command_lists_army(self):
        out = self.brain.handle("agents")
        self.assertIn("Trading Desk", out)
        self.assertIn("Trader", out)

    def test_objective_command_runs_orchestrator(self):
        import time
        out = self.brain.handle("objective review memory for a prototype")
        self.assertIn("queued", out)
        for _ in range(100):
            obj = self.brain.memory.get_objective(1)
            if obj and obj["status"] in ("done", "failed", "partial"):
                break
            time.sleep(0.1)
        self.assertEqual(obj["status"], "done")
        self.assertIn("Memory", obj["report"])
        status = self.brain.handle("objective status 1")
        self.assertIn("done", status)


class DashboardAgentsTests(unittest.TestCase):
    def test_api_agents_shape(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
            memory = Memory(Path(td) / "api.db")
            brain = Mock(memory=memory)
            server = serve_async(brain, port=0)
            try:
                with urlopen(f"http://127.0.0.1:{server.server_port}/api/agents", timeout=5) as r:
                    payload = json.loads(r.read())
            finally:
                server.shutdown()
                server.server_close()
                memory.close()
        names = [d["name"] for d in payload["departments"]]
        self.assertIn("Trading Desk", names)
        self.assertIn("Central Intelligence", names)
        self.assertEqual(len(AGENT_BY_ID), 13)


if __name__ == "__main__":
    unittest.main()
