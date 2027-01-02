"""Real OpenCode CLI, disposable workspace and synthetic loopback model. No provider credentials."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
from unittest.mock import patch

from zeno import config, coding_bridge
from zeno.brain import Brain
from zeno.conversation import run_turn
from zeno.memory import Memory


class Fixture(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        if self.path != "/v1/chat/completions":
            self.send_error(404)
            return
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if "trim and uppercase" in str(request["messages"]):
            self.server.received.set()
        answer = json.dumps(
            {"spec": {"steps": ["trim", "upper"]}, "input": " hi ", "expected": "HI"}
        )
        base = dict(id="chatcmpl-test", model="fixture", created=1720000000)
        if request.get("stream"):
            parts = [
                dict(
                    index=0,
                    delta=dict(role="assistant", content=answer),
                    finish_reason=None,
                ),
                dict(index=0, delta={}, finish_reason="stop"),
            ]
            wire = (
                "".join(
                    "data: "
                    + json.dumps(
                        dict(base, object="chat.completion.chunk", choices=[row])
                    )
                    + "\n\n"
                    for row in parts
                )
                + "data: [DONE]\n\n"
            )
            mime = "text/event-stream"
        else:
            wire = json.dumps(
                dict(
                    base,
                    object="chat.completion",
                    choices=[
                        dict(
                            index=0,
                            message=dict(role="assistant", content=answer),
                            finish_reason="stop",
                        )
                    ],
                )
            )
            mime = "application/json"
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(wire.encode())))
        self.end_headers()
        self.wfile.write(wire.encode())


def main():
    exe = coding_bridge.executable("opencode")
    if not exe:
        raise RuntimeError("Install OpenCode first.")
    native_run = subprocess.run
    with tempfile.TemporaryDirectory(prefix="zeno-oc-") as tmp, ThreadingHTTPServer(
        ("127.0.0.1", 0), Fixture
    ) as server:
        root = Path(tmp)
        server.received = threading.Event()
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()

        def isolated(argv, **opts):
            assert argv[0] == exe
            env = opts["env"]
            for key in (
                "USERPROFILE",
                "HOME",
                "APPDATA",
                "LOCALAPPDATA",
                "XDG_DATA_HOME",
                "XDG_STATE_HOME",
                "XDG_CONFIG_HOME",
                "XDG_CACHE_HOME",
                "OPENCODE_TEST_HOME",
            ):
                env[key] = tmp
            settings = json.loads(env["OPENCODE_CONFIG_CONTENT"])
            provider = {
                "npm": "@ai-sdk/openai-compatible",
                "name": "Local fixture",
                "options": {
                    "baseURL": f"http://127.0.0.1:{server.server_port}/v1",
                    "apiKey": "local-test",
                },
                "models": {"fixture": {"name": "fixture"}},
            }
            settings.update(
                enabled_providers=["fixture"],
                model="fixture/fixture",
                small_model="fixture/fixture",
                provider={"fixture": provider},
            )
            env.update(
                OPENCODE_CONFIG_CONTENT=json.dumps(settings),
                OPENCODE_DISABLE_DEFAULT_PLUGINS="1",
                OPENCODE_DISABLE_EXTERNAL_SKILLS="1",
                OPENCODE_DISABLE_AUTOUPDATE="1",
                OPENCODE_DISABLE_PROJECT_CONFIG="1",
                OPENCODE_DISABLE_MODELS_FETCH="1",
                HTTP_PROXY="http://127.0.0.1:1",
                HTTPS_PROXY="http://127.0.0.1:1",
                NO_PROXY="127.0.0.1",
                DO_NOT_TRACK="1",
            )
            opts["stderr"] = subprocess.PIPE
            result = native_run(argv, **opts)
            print(
                "OpenCode exit",
                result.returncode,
                "output bytes",
                len(result.stdout),
                "local request",
                server.received.is_set(),
            )
            return result

        with patch.object(config, "CONFIG_DIR", root), patch.object(
            coding_bridge, "executable", return_value=exe
        ):
            memory = Memory(root / "test.db")
            try:
                brain = Brain(memory)
                turn = run_turn(
                    brain,
                    "Build a tool called label to trim and uppercase text with OpenCode",
                    "voice",
                )
                assert turn["status"] == "waiting_approval"
                assert not server.received.is_set()
                with patch.object(coding_bridge.subprocess, "run", isolated):
                    result = brain._decide_action(turn["approval_id"], True)
                assert result.status == "partial" and server.received.is_set(), str(
                    result
                )
                (review,) = memory.pending_approvals()
                assert review["kind"] == "tool_install"
                assert brain._decide_action(review["id"], True).status == "done"
                assert (
                    run_turn(brain, "Run tool label on blue lamp", "text")["reply"]
                    == "BLUE LAMP"
                )
                print("Draft, installation and use verified.")
            finally:
                memory.close()
                server.shutdown()
                worker.join(2)


if __name__ == "__main__":
    main()
