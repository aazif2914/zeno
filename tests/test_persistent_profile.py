import json
import re
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.request import Request, urlopen

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from zeno import config, emotion, memory as memory_module
from zeno.brain import Brain
from zeno.memory import Memory
from zeno.conversation import run_turn
from zeno.dashboard import serve_async
from zeno.initiative import welcome


class PersistentProfile(unittest.TestCase):
    def test_profile_and_greeting_survive_close_and_reopen(self):
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / "memory.db"
            with patch("zeno.brain.call_brain", side_effect=AssertionError("Cloud request")):
                memory = Memory(db)
                brain = Brain(memory)
                for text in [
                    "My name is Mira", "My current project is Atlas",
                    "My goal is finish Atlas", "My favorite color is blue",
                    "My favorite food is pasta", "My hobby is cycling",
                    "My occupation is designer", "My birthday is June 2",
                ]:
                    run_turn(brain, text, "text")
                memory.remember("I enjoy cycling by the sea", source="chat #0", topic="user-profile")
                memory.close()
                memory = Memory(db)
                brain = Brain(memory)
                self.assertIn("Mira", welcome(memory)["title"])
                self.assertIn("Atlas", welcome(memory)["detail"])
                self.assertIn("blue", run_turn(brain, "What is my favorite color?", "text")["reply"])
                self.assertIn("cycling by the sea", run_turn(brain, "What do you know about me?", "text")["reply"])
                memory.close()

    def test_corrections_and_forgetting_survive_real_process_restarts(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as directory:
            for phase in ("seed", "correct", "verify"):
                result = subprocess.run([sys.executable, str(Path(__file__).resolve()), directory, phase],
                                        capture_output=True, text=True, timeout=30)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_corrected_details_guide_chat_without_rewriting_the_transcript(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as directory:
            memory = Memory(Path(directory) / "test.db")
            brain = Brain(memory)
            try:
                thread = memory.create_thread()["id"]
                for text in ("My current project is Old Lantern.",
                             "Actually, my current project is New Lantern."):
                    run_turn(brain, text, "text", thread_id=thread)
                with patch("zeno.brain.call_brain", return_value={"content": "We can plan the first step."}) as model:
                    run_turn(brain, "How should I plan the Lantern work?", "text", thread_id=thread)
                prompt = model.call_args.args[0]
                self.assertIn("New Lantern", prompt)
                self.assertNotIn("Old Lantern", prompt)
                self.assertIn("Old Lantern", memory.thread_turns(thread)[0]["text"])
            finally:
                brain.second_brain.close()
                memory.close()


def _restart_phase(root, phase):
    with patch.object(config, "CONFIG_DIR", root / "config"), \
         patch.object(config, "DATA_DIR", root / "data"), \
         patch.object(memory_module, "DATA_DIR", root / "data"), \
         patch.object(emotion, "_STATE_PATH", root / "emotion.json"), \
         patch("zeno.brain.call_brain", side_effect=AssertionError("This profile check must stay local.")):
        config.set_companion(mic_enabled=False, always_listening=False, voice_replies=False)
        if phase == "seed":
            owner_file = config.CONFIG_DIR / "owner.md"
            owner_file.write_text("# Owner profile\n\nName: Legacy Mira\n", encoding="utf-8")
            config.DATA_DIR.mkdir()
            legacy = sqlite3.connect(config.DATA_DIR / "zeno.db")
            try:
                with legacy:
                    legacy.execute("CREATE TABLE facts (id INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT NOT NULL, "
                                   "source TEXT NOT NULL DEFAULT 'boss', topic TEXT NOT NULL DEFAULT '', "
                                   "hash TEXT NOT NULL UNIQUE, created_at REAL NOT NULL)")
                    legacy.executemany("INSERT INTO facts (text,source,topic,hash,created_at) VALUES (?,?,?,?,?)", [
                        ("My answer length is detailed.", "companion profile", "answer length", "legacy-preference", 1),
                        ("I prefer detailed answers", "chat #0", "user-profile", "legacy-echo", 2),
                    ])
            finally:
                legacy.close()
        memory = Memory()
        brain = Brain(memory)
        brain.voice_on = False
        server = serve_async(brain, port=0)
        base = f"http://127.0.0.1:{server.server_port}"
        try:
            with urlopen(base, timeout=5) as page:
                token = re.search(r'name="zeno-token" content="([0-9a-f]+)"', page.read().decode())[1]

            def api(path, body=None):
                request = Request(base + path, data=json.dumps(body).encode() if body is not None else None,
                                  headers={"Content-Type": "application/json", "X-Zeno-Token": token})
                with urlopen(request, timeout=8) as response:
                    return json.load(response)

            thread = api("/api/threads/new", {})["thread"]["id"]

            def ask(text):
                return api("/api/chat", {"text": text, "thread_id": thread})

            if phase == "seed":
                assert "Legacy Mira" in api("/api/welcome")["welcome"]["title"]
                for message in ("Call me Mira.", "Actually, call me Amira.", "My project is Atlas.",
                                "Actually, my current project is Nova.", "I’m also working on Beacon.",
                                "I prefer detailed answers.", "Actually, I now prefer concise replies."):
                    assert ask(message)["status"] == "done", message
            elif phase == "correct":
                greeting = api("/api/welcome")["welcome"]
                assert "Amira" in greeting["title"] and "Nova" in greeting["detail"], greeting
                assert "Amira" in ask("What is my name?")["reply"]
                projects = ask("What projects am I working on?")["reply"]
                assert "Nova" in projects and "Beacon" in projects and "Atlas" not in projects, projects
                about = ask("What do you remember about me?")["reply"]
                assert "concise" in about and "detailed" not in about, about
                facts = api("/api/memory")["facts"]
                project = next(fact for fact in facts if fact["topic"] == "current project")
                assert project["origin"].startswith("chat #"), project
                endpoint = "/api/memory/fact"
                assert api(endpoint, {"id": project["id"], "action": "pin"})["ok"]
                assert api(endpoint, {"id": project["id"], "action": "edit", "text": "Nova Design"})["ok"]
                name = next(fact for fact in facts if fact["topic"] == "name")
                assert api(endpoint, {"id": name["id"], "action": "forget"})["ok"]
            else:
                greeting = api("/api/welcome")["welcome"]
                assert "Mira" not in greeting["title"] and "Nova Design" in greeting["detail"], greeting
                assert "haven’t told" in ask("What is my name?")["reply"]
                project = next(fact for fact in api("/api/memory")["facts"] if fact["topic"] == "current project")
                assert project["pinned"] and project["origin"] == "Memory editor", project
        finally:
            server.shutdown()
            server.server_close()
            brain.second_brain.close()
            memory.close()


if __name__ == "__main__":
    _restart_phase(Path(sys.argv[1]), sys.argv[2])
