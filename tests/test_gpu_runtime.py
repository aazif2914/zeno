import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch, MagicMock

import requests

from zeno import config, media_jobs, screen, agent_runtime as runtime
from zeno.providers import direct, router
from zeno.providers.base import ProviderError
from zeno.second_brain import SecondBrain
from zeno.actions import ActionResult


def sample_video():
    import io
    import av

    buf = io.BytesIO()
    with av.open(buf, "w", format="mp4") as output:
        stream = output.add_stream("mpeg4", rate=5)
        stream.width = stream.height = 32
        stream.pix_fmt = "yuv420p"
        for _ in range(3):
            frame = av.VideoFrame(32, 32, "yuv420p")
            for plane in frame.planes:
                plane.update(bytes([128]) * plane.buffer_size)
            for packet in stream.encode(frame):
                output.mux(packet)
        for packet in stream.encode():
            output.mux(packet)
    return buf.getvalue()


class GPU(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        for slot in config.GPU_SLOTS:
            direct.clear_gpu_cache(slot)
            self.addCleanup(direct.clear_gpu_cache, slot)
        self.p(config, "CONFIG_DIR", self.dir)
        self.p(config, "load_settings", lambda: {})
        self.p(media_jobs, "DATA_DIR", self.dir)
        self.p(media_jobs, "_jobs", {})

    def p(self, obj, name, value):
        cm = patch.object(obj, name, value)
        self.addCleanup(cm.stop)
        return cm.start()

    def test_settings(self):
        self.assertTrue(config.interaction_settings()["gpu_for_heavy"])
        self.assertFalse(config.interaction_settings()["gpu_for_chat"])
        config.save_gpu_endpoint("gpu_worker", "https://worker.test", "test", "abc")
        self.assertEqual(
            config.gpu_endpoint("gpu_worker")["base_url"], "https://worker.test/v1"
        )
        self.assertEqual(config.resolve_key("gpu_worker"), "abc")
        config.save_gpu_endpoint("gpu_primary", "https://primary.test/v1", "a", "key")
        self.assertEqual(config.custom_endpoint()["model"], "a")
        config.save_gpu_endpoint("gpu_worker", "", "", "")
        self.assertFalse(config.gpu_endpoint("gpu_worker")["base_url"])

    def test_model_swap_ttl_and_save(self):
        slot = "gpu_worker"
        config.save_gpu_endpoint(slot, "https://worker.test", "old", "x")
        health = Mock(status_code=200)
        health.json.return_value = dict(mode="llm", vision=True)
        models = Mock(status_code=200)
        models.json.side_effect = [
            dict(data=[dict(id=v)]) for v in ("abc", "def", "ghi")
        ]
        with patch.object(direct, "time") as clock, patch.object(
            requests, "get", side_effect=[health, models] * 3
        ) as get:
            clock.monotonic.return_value = 0
            self.assertEqual(direct.probe_gpu_endpoint(slot)["model"], "abc")
            self.assertEqual(direct.probe_gpu_endpoint(slot)["model"], "abc")
            self.assertEqual(get.call_count, 2)
            clock.monotonic.return_value = 61
            with patch.object(requests, "post") as post:
                post.return_value.status_code = 200
                post.return_value.json.return_value = {
                    "choices": [{"message": {"content": "yes"}}]
                }
                direct.call_direct(slot, "Hi", None)
                self.assertEqual(post.call_args.kwargs["json"]["model"], "def")
                self.assertEqual(post.call_args.kwargs["timeout"], (10, 180))
            config.save_gpu_endpoint(slot, "https://worker.test", "edited")
            self.assertEqual(direct.probe_gpu_endpoint(slot)["model"], "ghi")

    def test_cooldown(self):
        config.save_gpu_endpoint("gpu_primary", "https://gpu.test", "m", "x")
        for err in [Mock(status_code=404), Mock(status_code=503), requests.Timeout()]:
            direct.clear_gpu_cache("gpu_primary")
            with patch.object(requests, "get", side_effect=[err]) as get:
                for i in range(2):
                    self.assertFalse(direct.probe_gpu_endpoint("gpu_primary")["ok"])
                self.assertEqual(get.call_count, 1)

    def routes(self, purpose, win, preset="", **prefs):
        log = []

        def run(name):
            log.append(name)
            if name == win:
                return dict(content="result")
            raise ProviderError(
                "rate_limit" if name == "gemini" else "unavailable", "offline"
            )

        self.p(
            router, "interaction_settings", lambda: dict(prefer_ollama=False, **prefs)
        )
        self.p(
            router,
            "resolve_key",
            lambda n: "key" if n in ("gemini", "custom", "gpu_worker") else "",
        )
        self.p(router, "_cooldown", {})
        self.p(router, "_service_cooldown", {})
        self.p(router, "load_settings", lambda: {"zeno_mode": preset})
        self.p(router, "call_direct", lambda n, *a, **kw: run(n))
        self.p(router, "call_service", lambda *a, **kw: run("desktop"))
        self.p(router, "call_local", lambda *a, **kw: run("local"))
        self.p(
            direct,
            "probe_gpu_endpoint",
            lambda slot: dict(ok=True, mode="llm", model="m"),
        )
        router.call_brain("hello", purpose=purpose)
        return log

    def test_heavy(self):
        order = ["gpu_primary", "gpu_worker", "desktop", "local", "gemini"]
        for i, win in enumerate(order):
            self.assertEqual(self.routes("heavy", win), order[: i + 1])
        self.assertEqual(self.routes("complex", "gpu_worker"), order[:2])
        self.assertEqual(
            self.routes("heavy", "desktop", gpu_for_heavy=False), ["desktop"]
        )

    def test_chat_and_overflow(self):
        self.assertEqual(self.routes("chat", "gemini"), ["gemini"])
        self.assertEqual(
            self.routes("chat", "gpu_worker"), ["gemini", "gpu_primary", "gpu_worker"]
        )
        self.assertEqual(self.routes("chat", "gemini", gpu_for_chat=True), ["gemini"])

    def test_power_chat_preference(self):
        for target, order in [
            ("gpu_primary", ["gpu_primary"]),
            ("gpu_worker", ["gpu_primary", "gpu_worker"]),
            ("gemini", ["gpu_primary", "gpu_worker", "gemini"]),
        ]:
            self.assertEqual(self.routes("chat", target, preset="power", gpu_for_chat=True), order)
        self.assertEqual(self.routes("chat", "gemini", preset="instant", gpu_for_chat=True), ["gemini"])

    def test_vision(self):
        self.p(config, "companion_settings", lambda: dict(cloud_vision=True))
        self.p(screen, "grab_png", lambda: b"png")
        self.p(screen, "ocr_text", lambda b: "")
        self.p(screen, "_vision_png", lambda b: b)
        self.p(screen, "resolve_key", lambda p: "x")
        self.p(
            direct,
            "probe_gpu_endpoint",
            lambda slot: dict(ok=True, mode="llm", vision=slot == "gpu_worker"),
        )
        call = self.p(screen, "call_direct", Mock(return_value=dict(content="ok")))
        for prefer, first in [(False, "gemini"), (True, "gpu_worker")]:
            screen.describe_screen(prefer_gpu=prefer)
            self.assertEqual(call.call_args.args[0], first)

    def test_scope(self):
        model = Mock(
            side_effect=[
                dict(
                    tool_calls=[
                        dict(name="market_quote", arguments={"symbol": "DEMO"}),
                        dict(
                            name="position_size",
                            arguments=dict(account=1000, risk_pct=1, entry=10, stop=9),
                        ),
                        dict(name="crm_add_deal", arguments=dict(name="bad")),
                    ]
                ),
                dict(content="Review complete"),
            ]
        )
        with patch.object(
            runtime, "execute_tool_call", side_effect=["10", "10 units"]
        ) as execute:
            r = runtime.run_agent_with_tools(
                "trader", "test", llm_fn=model, data_dir=self.dir
            )
            self.assertEqual(r["tools_used"], ["market_quote", "position_size"])
            self.assertEqual(r["blocked"], ["crm_add_deal"])
            self.assertEqual(execute.call_count, 2)
            self.assertIn("Paper simulations", model.call_args.kwargs["system"])
            self.assertIn("10 units", model.call_args.args[0])

    def test_memory_and_sales(self):
        path = self.dir / "scope.db"
        sb = SecondBrain(path, seed=False)
        sb.save("sales", "widget", "widget sales only")
        sb.save("trading", "widget", "widget trading only")
        sb.close()
        sb = SecondBrain(path, seed=False)
        self.addCleanup(sb.close)
        model = Mock(
            side_effect=[
                dict(tool_calls=[dict(name="crm_pipeline", arguments={})]),
                dict(content="ready"),
            ]
        )
        with patch.object(runtime, "execute_tool_call", return_value="sales result"):
            r = runtime.run_agent_with_tools(
                "sales",
                "widget zeno-media-testkey",
                second_brain=sb,
                llm_fn=model,
                data_dir=self.dir,
            )
        self.assertEqual(r["tools_used"], ["crm_pipeline"])
        self.assertIn("widget sales only", model.call_args.args[0])
        self.assertNotIn("trading only", model.call_args.args[0])
        self.assertNotIn("testkey", model.call_args.args[0])

    def test_critic(self):
        r = runtime.run_agent_with_tools(
            "critic",
            "check",
            llm_fn=Mock(return_value="Profit 98765"),
            data_dir=self.dir,
        )
        self.assertIn("unverified number: 98765", r["audit"])
        self.assertFalse(r["tools_used"])

    def test_approval(self):
        b = SimpleNamespace(
            memory=None,
            _request_approval=Mock(
                return_value=ActionResult("review", "waiting_approval", 7)
            ),
        )
        model = Mock(
            return_value=dict(
                tool_calls=[dict(name="gpu_media_job", arguments=dict(prompt="sky"))]
            )
        )
        with patch.object(runtime, "execute_tool_call") as execute, patch(
            "zeno.daily_context.owner", return_value={}
        ):
            r = runtime.run_agent_with_tools(
                "creator", "video", brain=b, llm_fn=model, data_dir=self.dir
            )
            execute.assert_not_called()
            self.assertEqual(r["approval_id"], 7)
            self.assertEqual(r["tools_used"], [])

    def test_worker_gate(self):
        for health in [dict(ok=False), dict(ok=True, mode="llm")]:
            with patch.object(
                media_jobs, "probe_gpu_endpoint", return_value=health
            ), patch.object(requests, "request") as request:
                with self.assertRaises(ValueError):
                    media_jobs.submit_job("t2v", "test")
                request.assert_not_called()

    def test_artifact(self):
        r = Mock(headers={})
        r.iter_content.return_value = [b"0000ftypdata"]
        for bad in ["../bad.mp4", "a" * 32 + ".exe", "/tmp/x.mp4"]:
            with self.assertRaises(ValueError):
                media_jobs._download(r, bad)
        name = "a" * 32 + ".mp4"
        with patch.object(media_jobs, "MAX_BYTES", 4), self.assertRaises(ValueError):
            media_jobs._download(r, name)
        with self.assertRaises(ValueError):
            media_jobs._download(r, name)
        r.iter_content.return_value = [sample_video()]
        self.assertEqual(list((self.dir / "artifacts").iterdir()), [])
        self.assertEqual(
            Path(media_jobs._download(r, name)).parent, self.dir / "artifacts"
        )

    def test_worker_poll(self):
        jid = "d" * 32
        media_jobs._jobs[jid] = {}
        response = MagicMock()
        response.__enter__.return_value = response
        response.json.return_value = dict(status="completed")
        response.iter_content.return_value = [sample_video()]
        response.headers = {}
        with patch.object(media_jobs, "_request", return_value=response):
            media_jobs._poll({}, jid)
        self.assertEqual(media_jobs.recent_jobs()[0]["status"], "completed")
        self.assertAlmostEqual(media_jobs.recent_jobs()[0]["duration_seconds"], 0.6)

    def test_bots_and_war_room(self):
        from zeno import agent_bots, team_room

        b = SimpleNamespace(memory=None, suite=Mock())
        b.suite.deal_summary.return_value = dict(
            total=3, open_value=25, won_value=0, due_today=0
        )
        b.suite.deal_due.return_value = []
        prompts = []

        def model(prompt, **opts):
            prompts.append(prompt)
            if (
                opts.get("tools")
                and "Tool result" not in prompt
                and any(t["name"] == "crm_pipeline" for t in opts["tools"])
            ):
                return dict(tool_calls=[dict(name="crm_pipeline", arguments={})])
            return dict(content="We have 3 deals and 938 leads.")

        with patch.object(router, "call_brain", side_effect=model):
            out = agent_bots.run_bot("starter-sales", brain=b, data_dir=self.dir)
            self.assertTrue(out["ok"], out)
            saved = agent_bots.bots_summary(data_dir=self.dir)["starters"]
            self.assertEqual(
                next(x for x in saved if x["agent_id"] == "sales")["tools_used"],
                ["crm_pipeline"],
            )
            room = team_room.run_team_discussion(
                "Review sales",
                brain=b,
                agent_ids=["sales", "critic"],
                data_dir=self.dir,
            )
            msgs = room["thread"]["messages"]
            self.assertTrue(
                any("crm_pipeline" in m.get("tools_used", []) for m in msgs)
            )
            self.assertTrue(any("unverified number: 938" in m["text"] for m in msgs))
            self.assertTrue(
                any("TEAM ROUND 1" in p and "CRM: 3 deals" in p for p in prompts)
            )

    def test_custom_subset(self):
        from zeno.custom_agents import add_custom_agent

        with self.assertRaises(ValueError):
            add_custom_agent(
                "Planner",
                "Build my sales plan",
                playbook_id="sales",
                tools=["open_app"],
                data_dir=self.dir,
            )
        new = add_custom_agent(
            "Planner",
            "Build my sales plan",
            playbook_id="sales",
            tools=["crm_pipeline"],
            data_dir=self.dir,
        )
        self.assertEqual(new["memory_domain"], "sales")
        model = Mock(return_value="ok")
        runtime.run_agent_with_tools(new["id"], "plan", llm_fn=model, data_dir=self.dir)
        self.assertEqual(
            [t["name"] for t in model.call_args.kwargs["tools"]], ["crm_pipeline"]
        )

    def test_approve_once(self):
        from zeno.brain import Brain
        from zeno.memory import Memory

        m = Memory(self.dir / "review.db")
        self.addCleanup(m.close)
        brain = Brain.__new__(Brain)
        brain.memory = m
        model = Mock(
            return_value=dict(
                tool_calls=[dict(name="gpu_media_job", arguments=dict(prompt="sky"))]
            )
        )
        with patch.object(
            media_jobs, "submit_job", return_value={"id": "xyz"}
        ) as submit:
            r = runtime.run_agent_with_tools(
                "creator", "video", brain=brain, llm_fn=model, data_dir=self.dir
            )
            submit.assert_not_called()
            receipt = brain._decide_action(r["approval_id"], True)
            self.assertEqual(receipt.status, "queued", receipt)
            brain._execute_approved(r["approval_id"])
            submit.assert_called_once_with("t2v", "sky")

    def test_guide_and_private_paste(self):
        from zeno import commands, conversation

        with patch("zeno.workstation.open_url"), patch.object(
            direct, "probe_gpu_endpoint", return_value={"ok": True, "mode": "llm"}
        ):
            for cmd in ["connect my gpu", "connect to kaggle", "connect to colab"]:
                self.assertIsNotNone(commands.COMMAND_REGISTRY.dispatch(None, cmd, cmd))
            for prefix, slot in [
                ("gpu", "gpu_primary"),
                ("colab", "gpu_worker"),
                ("media", "gpu_worker"),
            ]:
                key = "zeno-" + prefix + "-" + "a" * 32
                text = (
                    "Tunnel URL : https://demo.trycloudflare.com/v1\nModel : demo\nAPI Key : "
                    + key
                )
                self.assertTrue(conversation.private_input(text))
                self.assertNotIn(key, conversation.redact_command(text))
                self.assertEqual(
                    commands.COMMAND_REGISTRY.dispatch(None, text, text.lower()).status,
                    "done",
                )
                self.assertEqual(config.gpu_endpoint(slot)["api_key"], key)

    def test_worker_submit(self):
        jid = "e" * 32
        reply = MagicMock()
        reply.__enter__.return_value = reply
        reply.json.return_value = {"job_id": jid}
        with patch.object(
            media_jobs, "probe_gpu_endpoint", return_value={"ok": True, "mode": "media"}
        ), patch.object(media_jobs, "_request", return_value=reply), patch.object(
            media_jobs.threading, "Thread"
        ) as thread:
            job = media_jobs.submit_job("t2v", "clouds")
            self.assertTrue(thread.call_args.kwargs["daemon"])
            thread.return_value.start.assert_called_once()
            self.assertEqual(job["status"], "queued")

    def test_real_loopback_swap_to_media(self):
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        from threading import Thread
        import time

        jid = "c" * 32
        mode = ["llm"]
        paths = []
        submissions = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                paths.append(self.path)
                if self.headers.get("Authorization") != "Bearer fixture":
                    self.send_error(401)
                    return
                if self.path == "/v1/health":
                    result = dict(ok=True, mode=mode[0], model="fixture", vision=True)
                elif self.path == "/v1/models":
                    result = dict(data=[dict(id="live")])
                elif self.path == "/v1/chat/completions":
                    data = json.loads(
                        self.rfile.read(int(self.headers["Content-Length"]))
                    )
                    result = dict(choices=[dict(message=dict(content=data["model"]))])
                elif self.path == "/media/jobs":
                    # Consume the POST before closing the socket. An unread
                    # request body can cause Windows to reset the connection.
                    payload = self.rfile.read(int(self.headers["Content-Length"]))
                    submissions.append((self.command, json.loads(payload)))
                    result = dict(job_id=jid)
                elif self.path == "/media/jobs/" + jid:
                    result = dict(status="completed", job_id=jid)
                elif self.path == "/media/jobs/" + jid + "/file":
                    result = sample_video()
                else:
                    self.send_error(404)
                    return
                self.send_response(202 if self.path == "/media/jobs" else 200)
                self.end_headers()
                self.wfile.write(
                    result if isinstance(result, bytes) else json.dumps(result).encode()
                )

            do_POST = do_GET

        with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
            Thread(target=server.serve_forever, daemon=True).start()
            try:
                base = "http://127.0.0.1:" + str(server.server_port)
                config.save_gpu_endpoint("gpu_worker", base, "saved", "fixture")
                self.assertEqual(
                    direct.call_direct("gpu_worker", "hello", None)["content"], "live"
                )
                mode[0] = "media"
                config.save_gpu_endpoint("gpu_worker", base, "media", "fixture")
                with self.assertRaises(ProviderError):
                    direct.call_direct("gpu_worker", "hello", None)
                media_jobs.submit_job("t2v", "test")
                for _ in range(100):
                    if media_jobs.recent_jobs()[0]["status"] != "queued":
                        break
                    time.sleep(0.02)
                self.assertEqual(media_jobs.recent_jobs()[0]["status"], "completed")
                self.assertEqual(paths.count("/v1/models"), 1)
                self.assertEqual(paths.count("/v1/chat/completions"), 1)
                self.assertEqual(submissions, [("POST", {"kind":"t2v", "prompt":"test"})])
            finally:
                server.shutdown()

    def test_no_gpu_for_normal_chat_and_optional_fallback(self):
        self.p(router, "_service_cooldown", {})
        self.p(router, "load_settings", lambda: {})
        self.p(
            router,
            "resolve_key",
            lambda n: "key" if n in ("custom", "gpu_worker") else "",
        )
        self.p(router, "interaction_settings", lambda: dict(prefer_ollama=False))
        self.p(router, "call_service", Mock(return_value=dict(content="service")))
        self.p(router, "call_direct", Mock(return_value=dict(content="GPU")))
        probe = self.p(
            direct,
            "probe_gpu_endpoint",
            Mock(return_value=dict(ok=True, mode="llm", model="m")),
        )
        self.assertEqual(router.call_brain("hello")["content"], "service")
        probe.assert_not_called()
        self.p(
            router,
            "interaction_settings",
            lambda: dict(prefer_ollama=False, gpu_for_chat=True),
        )
        self.assertEqual(router.call_brain("hello")["content"], "GPU")
        self.p(
            router,
            "interaction_settings",
            lambda: dict(local_only=True, prefer_ollama=False),
        )
        probe.reset_mock()
        with self.assertRaises(ProviderError):
            router.call_brain("trade", purpose="heavy")
        probe.assert_not_called()
