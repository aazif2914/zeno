import json
import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch, Mock

from zeno import config
from zeno.providers import ollama


class LocalModels(unittest.TestCase):
    def test_picker_filters_and_saves(self):
        with TemporaryDirectory() as td, patch.object(config, "CONFIG_DIR", Path(td)), \
                patch.object(ollama.requests, "Session") as factory:
            session = factory.return_value.__enter__.return_value
            session.get.return_value.json.return_value = {"models": [
                {"name": "demo:1b"}, {"name": "vectors:latest"},
                {"name": "remote:cloud"}, {"name": "redirected:latest"}]}
            session.post.side_effect = [
                Mock(status_code=200, **{"json.return_value": data}) for data in [
                    {"capabilities":["completion"]}, {"capabilities":["embedding"]},
                    {"capabilities":["completion"], "remote_host":"https://example.invalid"}]]
            self.assertEqual(ollama.chat_models(), ["demo:1b"])
            path = Path(td) / "config.json"
            path.write_text('{"existing":true}')
            config.save_ollama_chat_model("demo:1b")
            self.assertTrue(json.loads(path.read_text())["existing"])
            self.assertEqual(ollama.status()["model"], "demo:1b")
            session.post.side_effect = None
            session.post.return_value.status_code = 200
            session.post.return_value.json.return_value = {"capabilities":["completion"]}
            session.post.return_value.__enter__.return_value.iter_lines.return_value = [
                b'{"message":{"content":"OK"}}']
            reply = ollama.call_ollama("hello", "test")
            self.assertEqual(reply["model"], "demo:1b")
            self.assertEqual(session.post.call_args.kwargs["json"]["model"], "demo:1b")
            self.assertFalse(session.trust_env)
