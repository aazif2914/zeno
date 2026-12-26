import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

from zeno import config, screen
from zeno.providers import local_web, ollama, router


class ColabAndLocalFeaturesTests(unittest.TestCase):
    def test_notebook_json_valid(self):
        nb_path = Path(__file__).resolve().parent.parent / "deploy" / "ZenO_Colab_GPU_Server.ipynb"
        nb = json.loads(nb_path.read_text(encoding="utf-8"))
        self.assertEqual(nb["nbformat"], 4)
        self.assertGreaterEqual(len(nb["cells"]), 3)

    def test_interaction_defaults_include_colab_and_web(self):
        with TemporaryDirectory() as td, patch.object(config, "CONFIG_DIR", Path(td)):
            opts = config.interaction_settings()
            self.assertFalse(opts["prefer_colab"])
            self.assertTrue(opts["local_web_search"])
            updated = config.set_interaction({"prefer_colab": True, "local_web_search": False})
            self.assertTrue(updated["prefer_colab"])
            self.assertFalse(updated["local_web_search"])

    def test_local_web_parser_and_trigger(self):
        self.assertFalse(local_web.wants_web_context("hi"))
        self.assertTrue(local_web.wants_web_context("what is the latest news on python"))
        html = (
            '<a class="result__a" href="https://duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fa">Example Title</a>'
            '<a class="result__snippet">Short snippet text.</a>'
        )
        parser = local_web._DDGParser()
        parser.feed(html)
        self.assertEqual(len(parser.results), 1)
        self.assertEqual(parser.results[0]["url"], "https://example.com/a")
        self.assertEqual(parser.results[0]["title"], "Example Title")

    def test_prefer_colab_routes_custom_first(self):
        seen = []

        def fake_direct(name, prompt, system, tools=None, image_b64=None):
            seen.append(name)
            return {"content": "from colab", "model": "qwen2.5:7b-instruct", "via": f"direct-{name}"}

        with patch.object(router, "interaction_settings", return_value={"local_only": False, "prefer_ollama": False, "prefer_colab": True, "local_web_search": False}), \
                patch.object(router, "load_settings", return_value={"mode": "direct"}), \
                patch.object(router, "resolve_key", side_effect=lambda n: "k-" + n if n in ("gemini", "custom") else ""), \
                patch.object(config, "custom_endpoint", return_value={"base_url": "https://demo.trycloudflare.com/v1", "model": "qwen2.5:7b-instruct", "api_key": "k-custom"}), \
                patch.object(router, "call_direct", side_effect=fake_direct), \
                patch.object(router, "reply_text_sink") as sink:
            sink.get.return_value = None
            res = router.call_brain("explain compound interest")
            self.assertEqual(seen, ["custom"])
            self.assertEqual(res["content"], "from colab")

    def test_screen_tries_local_vision_when_cloud_off(self):
        fake_png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
        with patch.object(screen, "grab_png", return_value=fake_png), \
                patch.object(screen, "ocr_text", return_value=""), \
                patch.object(screen, "_vision_png", return_value=fake_png), \
                patch.object(config, "companion_settings", return_value={"cloud_vision": False}), \
                patch.object(ollama, "call_ollama_vision", return_value={"content": "VS Code is open", "model": "moondream", "via": "ollama-vision"}):
            got = screen.describe_screen("What is open?")
            self.assertEqual(got["via"], "ollama-vision")
            self.assertIn("VS Code", got["text"])

    def test_screen_tries_colab_vision_first_when_preferred(self):
        fake_png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
        with patch.object(screen, "grab_png", return_value=fake_png), \
                patch.object(screen, "ocr_text", return_value=""), \
                patch.object(screen, "_vision_png", return_value=fake_png), \
                patch.object(config, "companion_settings", return_value={"cloud_vision": True}), \
                patch.object(config, "interaction_settings", return_value={"prefer_colab": True}), \
                patch.object(screen, "resolve_key", return_value="k-custom"), \
                patch.object(config, "custom_endpoint", return_value={"base_url": "https://demo.trycloudflare.com/v1", "model": "qwen2.5vl:7b", "api_key": "k-custom"}), \
                patch.object(screen, "call_direct", return_value={"content": "Dashboard visible", "via": "direct-custom"}):
            got = screen.describe_screen("What is on screen?")
            self.assertEqual(got["via"], "direct-custom")
            self.assertIn("Dashboard", got["text"])


if __name__ == "__main__":
    unittest.main()


class CreatorAndColabCommandTests(unittest.TestCase):
    def test_creator_intro_command(self):
        from zeno import commands

        res = commands.COMMAND_REGISTRY.dispatch(None, "who built you?", "who built you?")
        self.assertIsNotNone(res)
        self.assertIn("Aazif", str(res))
        self.assertIn("16-year-old", str(res))
        self.assertIn("Tamil Nadu, India", str(res))

    def test_colab_guide_command(self):
        from zeno import commands, workstation

        with patch.object(workstation, "open_url", return_value={"ok": True, "detail": "opened"}) as opener:
            res = commands.COMMAND_REGISTRY.dispatch(None, "connect to colab", "connect to colab")
            self.assertIsNotNone(res)
            self.assertIn("T4 GPU", str(res))
            self.assertIn("3 lines", str(res))
            opener.assert_called_once_with("https://colab.research.google.com/")

    def test_colab_paste_auto_connects(self):
        import requests
        from zeno import commands

        pasted = (
            "Colab Tunnel URL : https://demo-test-abc.trycloudflare.com/v1\n"
            "Model            : qwen2.5:14b-instruct\n"
            "API Key          : zeno-colab-0123456789abcdef\n"
        )
        ok_resp = MagicMock(status_code=200)
        with patch.object(config, "set_custom_endpoint") as set_ep, \
                patch.object(config, "set_key") as set_k, \
                patch.object(config, "set_interaction") as set_i, \
                patch.object(requests, "get", return_value=ok_resp):
            res = commands.COMMAND_REGISTRY.dispatch(None, pasted, pasted.lower())
            self.assertIsNotNone(res)
            self.assertEqual(res.status, "done")
            set_ep.assert_called_once_with("https://demo-test-abc.trycloudflare.com/v1", "qwen2.5:14b-instruct")
            set_k.assert_called_once_with("custom", "zeno-colab-0123456789abcdef")
            set_i.assert_called_once_with({"prefer_colab": True})

    def test_phone_pa_creator_story_keeps_location_broad(self):
        from zeno import phone_pa

        with TemporaryDirectory() as td:
            res = phone_pa.handle_call_turn(
                "call-creator-1",
                "Who built you?",
                caller="Stranger",
                data_dir=Path(td),
            )
            self.assertIn("Aazif", res["reply"])
            self.assertIn("16-year-old", res["reply"])
            self.assertIn("India", res["reply"])
            self.assertNotIn("Tamil Nadu", res["reply"])
