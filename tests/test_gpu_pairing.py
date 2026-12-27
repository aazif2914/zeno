import ast
import http.client
import http.server
import json
import re
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import requests

from zeno import config, conversation, dashboard, gpu_pairing, private_text
from zeno.brain import Brain
from zeno.memory import Memory
from zeno.providers import direct


class GpuPairingTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(td.cleanup)
        self.dir = Path(td.name)
        p_cfg = patch.object(config, "CONFIG_DIR", self.dir)
        p_cfg.start()
        self.addCleanup(p_cfg.stop)
        for slot in config.GPU_SLOTS:
            direct.clear_gpu_cache(slot)
            self.addCleanup(direct.clear_gpu_cache, slot)

    def test_paired_notebooks_valid_ast_and_hide_api_key(self):
        for name, kind in gpu_pairing.NOTEBOOKS.items():
            raw = gpu_pairing.paired_notebook(name)
            doc = json.loads(raw)
            self.assertEqual(doc["nbformat"], 4)
            code_cells = [c for c in doc["cells"] if c["cell_type"] == "code"]
            self.assertGreaterEqual(len(code_cells), 3)
            for idx, cell in enumerate(code_cells):
                src = "".join(cell["source"])
                ast.parse(src, filename=f"{name}:cell{idx}")
                self.assertFalse(
                    any("print(" in ln and "API_KEY" in ln for ln in src.splitlines()),
                    f"API_KEY printed in {name}",
                )
            tail = "".join(code_cells[-1]["source"])
            self.assertIn(f"ZP1.{kind}.", tail)
            self.assertIn("_zeno_pair", tail)

    def test_pair_handler_single_use_and_expiry(self):
        ns = {}
        exec("_zeno_secret = 'valid-secret-123456789012'\n" + gpu_pairing.PAIR_HANDLER, ns)
        api_key = "zeno-gpu-" + "a" * 32

        class TestHandler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                if ns["_zeno_pair"](self, api_key):
                    return
                self.send_response(404)
                self.end_headers()

            def log_message(self, *args):
                pass

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), TestHandler)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            port = srv.server_port
            # Wrong secret -> 403
            r_bad = requests.post(
                f"http://127.0.0.1:{port}/zeno/pair",
                headers={"Authorization": "Bearer wrong-secret-000000000000"},
                timeout=5,
            )
            self.assertEqual(r_bad.status_code, 403)
            # Valid secret -> 200 with key
            r_ok = requests.post(
                f"http://127.0.0.1:{port}/zeno/pair",
                headers={"Authorization": "Bearer valid-secret-123456789012"},
                timeout=5,
            )
            self.assertEqual(r_ok.status_code, 200)
            self.assertEqual(r_ok.json()["key"], api_key)
            # Replay same secret -> 403 (single use)
            r_replay = requests.post(
                f"http://127.0.0.1:{port}/zeno/pair",
                headers={"Authorization": "Bearer valid-secret-123456789012"},
                timeout=5,
            )
            self.assertEqual(r_replay.status_code, 403)
            # Expired secret -> 403
            ns["_zeno_secret"] = "expired-secret-1234567890"
            ns["_zeno_until"] = 0
            r_exp = requests.post(
                f"http://127.0.0.1:{port}/zeno/pair",
                headers={"Authorization": "Bearer expired-secret-1234567890"},
                timeout=5,
            )
            self.assertEqual(r_exp.status_code, 403)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_redeem_happy_paths_and_rejections(self):
        secret = "A" * 24
        # Requires power mode
        with self.assertRaises(ValueError):
            gpu_pairing.redeem(f"ZP1.k.demo-host.{secret}")

        config.select_zeno_mode("power")

        def make_resp(status, payload):
            r = Mock(status_code=status)
            r.raw.read.return_value = json.dumps(payload).encode("utf-8")
            r.__enter__ = Mock(return_value=r)
            r.__exit__ = Mock(return_value=False)
            return r

        # Kaggle LLM with model fallback to ids[0]
        k_key = "zeno-gpu-" + "1" * 32
        with patch.object(
            requests,
            "request",
            side_effect=[
                make_resp(200, {"key": k_key}),
                make_resp(200, {"ok": True, "mode": "llm", "vision": True, "model": "stale-name"}),
                make_resp(200, {"data": [{"id": "qwen4-35b-a3b-q4_k_m"}]}),
            ],
        ):
            res = gpu_pairing.redeem(f"ZP1.k.demo-host.{secret}")
        self.assertEqual(res["slot"], "gpu_primary")
        self.assertEqual(res["model"], "qwen4-35b-a3b-q4_k_m")
        self.assertTrue(res["vision"])
        self.assertNotIn("key", res)
        self.assertEqual(config.gpu_endpoint("gpu_primary")["base_url"], "https://demo-host.trycloudflare.com/v1")
        self.assertEqual(config.resolve_key("custom"), k_key)

        # Colab media worker
        m_key = "zeno-media-" + "2" * 32
        with patch.object(
            requests,
            "request",
            side_effect=[
                make_resp(200, {"key": m_key}),
                make_resp(200, {"ok": True, "mode": "media", "vision": False, "model": "wan2.2-ti2v-5b"}),
            ],
        ):
            res_m = gpu_pairing.redeem(f"ZP1.m.media-host.{secret}")
        self.assertEqual(res_m["slot"], "gpu_worker")
        self.assertEqual(res_m["mode"], "media")
        self.assertEqual(res_m["model"], "wan2.2-ti2v-5b")
        self.assertEqual(config.gpu_endpoint("gpu_worker")["api_key"], m_key)

        # Wrong prefix rejected
        with patch.object(requests, "request", return_value=make_resp(200, {"key": "wrong-prefix"})):
            with self.assertRaises(ValueError):
                gpu_pairing.redeem(f"ZP1.c.bad-host.{secret}")

        # Secret echoed inside model rejected
        c_key = "zeno-colab-" + "3" * 32
        with patch.object(
            requests,
            "request",
            side_effect=[
                make_resp(200, {"key": c_key}),
                make_resp(200, {"ok": True, "mode": "llm", "model": secret}),
                make_resp(200, {"data": [{"id": secret}]}),
            ],
        ):
            with self.assertRaises(ValueError):
                gpu_pairing.redeem(f"ZP1.c.leak-host.{secret}")

        # Malformed code rejected
        with self.assertRaises(ValueError):
            gpu_pairing.redeem("not-a-code")

    def test_redaction_and_private_input(self):
        sample = f"pair me ZP1.k.demo-host.{'B' * 24} and zeno-gpu-{'c' * 32}"
        self.assertTrue(conversation.private_input(sample))
        masked = private_text.mask_secrets(sample)
        self.assertNotIn("B" * 24, masked)
        self.assertNotIn("c" * 32, masked)
        self.assertIn("[pairing code hidden]", masked)
        self.assertIn("[credential hidden]", masked)


class GpuPairingDashboardTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(td.cleanup)
        self.dir = Path(td.name)
        p_cfg = patch.object(config, "CONFIG_DIR", self.dir)
        p_cfg.start()
        self.addCleanup(p_cfg.stop)
        mem = Memory(self.dir / "zeno.db")
        self.addCleanup(mem.close)
        brain = Brain(mem)
        handler_cls = dashboard.make_handler(brain)
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
        self.port = self.srv.server_port
        t = threading.Thread(target=self.srv.serve_forever, daemon=True)
        t.start()
        self.addCleanup(handler_cls.close_phone)
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        self.token = re.search(
            r'name="zeno-token" content="([^"]+)"',
            self._req("GET", "/")[2].decode("utf-8"),
        ).group(1)

    def _req(self, method, path, body=None, token=False):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            headers = {}
            if token:
                headers["X-Zeno-Token"] = self.token
            data = None
            if body is not None:
                headers["Content-Type"] = "application/json"
                data = json.dumps(body).encode("utf-8")
            conn.request(method, path, body=data, headers=headers)
            r = conn.getresponse()
            raw = r.read()
            return r.status, dict(r.getheaders()), raw
        finally:
            conn.close()

    def test_first_launch(self):
        def get():
            return json.loads(self._req("GET", "/api/zeno-mode", token=True)[2])
        self.assertTrue(get()["first_launch"])
        self._req("POST", "/api/zeno-mode", {"mode": "later"}, token=True)
        self.assertEqual(get(), {"first_launch": False, "mode": ""})
        self._req("POST", "/api/zeno-mode", {"mode": "local"}, token=True)
        self.assertEqual(get()["mode"], "local")
        self.assertTrue(config.interaction_settings()["local_only"])

    def test_mode_notebook_and_pair_routes(self):
        # Unauthorized mutation blocked
        self.assertEqual(self._req("POST", "/api/zeno-mode", {"mode": "power"}, token=False)[0], 401)
        self.assertEqual(self._req("POST", "/api/gpu/pair", {"code": "x"}, token=False)[0], 401)
        # Notebook requires token
        self.assertEqual(self._req("GET", "/api/gpu/notebook?name=ZenO_Kaggle_2xT4_Flagship.ipynb", token=False)[0], 401)
        # Invalid mode rejected
        self.assertEqual(self._req("POST", "/api/zeno-mode", {"mode": "turbo"}, token=True)[0], 400)
        # Switch to power mode and confirm system-console reports it
        code, _, raw = self._req("POST", "/api/zeno-mode", {"mode": "power"}, token=True)
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(raw)["zeno_mode"], "power")
        code, _, raw = self._req("GET", "/api/system-console", token=True)
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(raw)["zeno_mode"], "power")
        # Power mode serves paired notebook by default, raw when paired=0
        code, _, raw_p = self._req("GET", "/api/gpu/notebook?name=ZenO_Kaggle_2xT4_Flagship.ipynb", token=True)
        self.assertEqual(code, 200)
        self.assertIn(b"ZP1.k.", raw_p)
        code, _, raw_m = self._req("GET", "/api/gpu/notebook?name=ZenO_Kaggle_2xT4_Flagship.ipynb&paired=0", token=True)
        self.assertEqual(code, 200)
        self.assertNotIn(b"ZP1.k.", raw_m)
        # Pair endpoint calls redeem and attaches health without leaking secret
        secret = "Z" * 24
        with patch.object(
            gpu_pairing,
            "redeem",
            return_value={"slot": "gpu_primary", "model": "qwen4-35b-a3b-q4_k_m", "mode": "llm", "vision": True, "ok": True},
        ), patch.object(
            direct,
            "probe_gpu_endpoint",
            return_value={"ok": True, "mode": "llm", "vision": True, "model": "qwen4-35b-a3b-q4_k_m"},
        ):
            code, _, body = self._req("POST", "/api/gpu/pair", {"code": f"ZP1.k.demo.{secret}"}, token=True)
        self.assertEqual(code, 200)
        self.assertNotIn(secret.encode(), body)
        parsed = json.loads(body)
        self.assertTrue(parsed["ok"])
        self.assertTrue(parsed["health"]["vision"])


if __name__ == "__main__":
    unittest.main()
