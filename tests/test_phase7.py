import os
import socket
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from zeno import confirm, reflect, workstation
from zeno.memory import Memory


class ConfirmTokenTests(unittest.TestCase):
    def test_forged_unapproved_and_replayed_tokens_fail(self):
        with tempfile.TemporaryDirectory() as directory:
            memory = Memory(Path(directory) / "zeno.db")
            try:
                secret = confirm.load_or_create_secret(Path(directory) / "secret.hex")
                approval_id, token = confirm.issue(
                    memory, secret, "connect_execute", "Run launch_app?",
                    {"device_id": "d1", "action": "launch_app"})
                # Not yet approved by the human: consume must fail.
                self.assertIsNone(confirm.consume(memory, secret, "connect_execute", token))
                # Forged MAC and tampered id fail verification outright.
                forged = f"{approval_id}." + "0" * 64
                self.assertIsNone(confirm.verify(memory, secret, "connect_execute", forged))
                other_id = f"{approval_id + 1}.{token.split('.', 1)[1]}"
                self.assertIsNone(confirm.verify(memory, secret, "connect_execute", other_id))
                # Wrong secret fails even with a genuine-looking token.
                self.assertIsNone(confirm.verify(memory, b"x" * 32, "connect_execute", token))

                self.assertTrue(memory.decide(approval_id, approve=True))
                payload = confirm.consume(memory, secret, "connect_execute", token)
                self.assertEqual(payload["action"], "launch_app")
                # Single-use: the row is claimed, replay fails.
                self.assertIsNone(confirm.consume(memory, secret, "connect_execute", token))
            finally:
                memory.close()


class ReflectTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Windows process handle check")
    def test_child_process_exit_is_detected(self):
        import subprocess
        import sys

        with subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE,
                              creationflags=subprocess.CREATE_NO_WINDOW) as child:
            check = {"kind": "process_running", "pid": child.pid}
            try:
                self.assertTrue(reflect.check_one(check)["ok"])
            finally:
                child.communicate(b"done\n", timeout=30)
            self.assertFalse(reflect.check_one(check)["ok"])


    def test_file_port_and_process_checks(self):
        with tempfile.TemporaryDirectory() as directory:
            f = Path(directory) / "a.txt"
            f.write_text("hello reflection", encoding="utf-8")
            self.assertTrue(reflect.check_one({"kind": "file_exists", "path": str(f)})["ok"])
            self.assertFalse(reflect.check_one(
                {"kind": "file_exists", "path": str(f) + ".nope"})["ok"])
            self.assertTrue(reflect.check_one(
                {"kind": "file_contains", "path": str(f), "text": "reflection"})["ok"])
            self.assertTrue(reflect.check_one(
                {"kind": "dir_exists", "path": directory})["ok"])
            self.assertFalse(reflect.check_one({"kind": "nope_kind"})["ok"])

            listener = socket.socket()
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            port = listener.getsockname()[1]
            try:
                self.assertTrue(reflect.check_one(
                    {"kind": "port_open", "host": "127.0.0.1", "port": port})["ok"])
            finally:
                listener.close()
            self.assertFalse(reflect.check_one(
                {"kind": "port_open", "host": "127.0.0.1", "port": port})["ok"])

            self.assertTrue(reflect.check_one(
                {"kind": "process_running", "pid": os.getpid()})["ok"])
            self.assertFalse(reflect.check_one(
                {"kind": "process_running", "pid": 4_208_649})["ok"])

            combined = reflect.verify_expectations([
                {"kind": "file_exists", "path": str(f)},
                {"kind": "file_missing", "path": str(f) + ".nope"},
            ])
            self.assertTrue(combined["ok"])


class UndoTests(unittest.TestCase):
    def test_move_write_delete_roundtrip(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.object(workstation, "DATA_DIR", root), \
                    patch.object(workstation, "UNDO_FILE", root / "undo.json"):
                # Move + undo
                src = root / "a.txt"
                src.write_text("alpha", encoding="utf-8")
                dst = root / "sub" / "b.txt"
                res = workstation.undoable_move(str(src), str(dst))
                self.assertTrue(res["ok"] and res["verified"])
                self.assertTrue(workstation.undo_last()["ok"])
                self.assertTrue(src.exists() and not dst.exists())

                # Write-new + undo removes it
                created = root / "c.txt"
                res = workstation.undoable_write(str(created), "brand new")
                self.assertTrue(res["ok"] and res["verified"])
                self.assertTrue(workstation.undo_last()["ok"])
                self.assertFalse(created.exists())

                # Write-over + undo restores previous content
                res = workstation.undoable_write(str(src), "overwritten")
                self.assertTrue(res["ok"])
                self.assertEqual(src.read_text(encoding="utf-8"), "overwritten")
                self.assertTrue(workstation.undo_last()["ok"])
                self.assertEqual(src.read_text(encoding="utf-8"), "alpha")

                # Delete (via trash) + undo restores
                res = workstation.undoable_delete(str(src))
                self.assertTrue(res["ok"] and res["verified"])
                self.assertFalse(src.exists())
                self.assertTrue(workstation.undo_last()["ok"])
                self.assertEqual(src.read_text(encoding="utf-8"), "alpha")

                self.assertFalse(workstation.undo_last()["ok"])


class SkillForgeTests(unittest.TestCase):
    def test_clean_skill_staged_banned_skill_rejected(self):
        from zeno.skill_forge import forge_skill

        clean = {"content": "```python\nimport re\n\ndef run(ctx):\n    text = ctx.get('text', '')\n    return {'words': [w for w in re.findall(r'\\w+', text)]}\n```"}
        with tempfile.TemporaryDirectory() as directory:
            res = forge_skill("count words in text", Path(directory),
                              answer_fn=lambda p, **kw: clean)
            self.assertTrue(res["ok"])
            self.assertTrue(Path(res["path"]).exists())

            banned = {"content": "```python\nimport os\n\ndef run(ctx):\n    return {'x': os.getcwd()}\n```"}
            res = forge_skill("evil skill", Path(directory),
                              answer_fn=lambda p, **kw: banned)
            self.assertFalse(res["ok"])
            self.assertIn("banned import", res["detail"])


    def test_forge_auto_register(self):
        from zeno.skill_forge import forge_skill, list_registered

        clean = {"content": "```python\nimport re\n\ndef run(ctx):\n    return {'words': [w for w in re.findall(r'\\w+', ctx.get('text', ''))]}\n```"}
        with tempfile.TemporaryDirectory() as directory:
            res = forge_skill("count words", Path(directory),
                              answer_fn=lambda p, **kw: clean, auto_register=True)
            self.assertTrue(res["ok"])
            self.assertTrue(res.get("registered"))
            self.assertEqual(len(list_registered(Path(directory))), 1)


class SkillRegisterTests(unittest.TestCase):
    def test_register_rechecks_and_pins_hash(self):
        from zeno.skill_forge import list_registered, register_skill

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            staged = root / "word_count.py"
            staged.write_text("import re\n\ndef run(ctx):\n    return {'n': len(re.findall(r'\\w+', ctx.get('text', '')))}\n",
                              encoding="utf-8")
            res = register_skill(staged, root)
            self.assertTrue(res["ok"])
            registered = list_registered(root)
            self.assertEqual(len(registered), 1)
            self.assertEqual(len(registered[0]["sha256"]), 64)
            again = register_skill(staged, root)
            self.assertFalse(again["ok"])  # already registered

            evil = root / "evil.py"
            evil.write_text("import subprocess\n\ndef run(ctx):\n    return {}\n",
                            encoding="utf-8")
            self.assertFalse(register_skill(evil, root)["ok"])


class FlowStateTests(unittest.TestCase):
    def test_reopens_saved_targets_after_reload_and_reports_partial_results(self):
        from zeno.flowstate import FlowStateStore, launch_snapshot

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as directory:
            folder = Path(directory)
            store = FlowStateStore(folder / "projects.json")
            store.save("Demo", {"folders": [str(folder / "missing")], "apps": ["calculator"],
                                "tabs": ["https://example.com/"], "restore_thread": False})
            with self.assertRaises(ValueError):
                store.save("Demo", {}, overwrite=False)
            snapshot = FlowStateStore(folder / "projects.json").get("Demo")
            with patch("zeno.workstation.open_app", return_value={"ok": True, "detail": "launched"}) as app, \
                 patch("zeno.workstation.open_url", return_value={"ok": True, "detail": "opened"}) as url:
                result = launch_snapshot(snapshot, None)
                app.assert_called_once_with("calculator")
                url.assert_called_once_with("https://example.com/", new_tab=True)
            self.assertEqual(result["status"], "partial")
            self.assertEqual([row["ok"] for row in result["results"]], [False, True, True])
            with self.assertRaises(ValueError):
                store.save("Invalid", {"tabs": ["file:///secret.txt"]})

    def test_snapshot_roundtrip_and_restore(self):
        from zeno.flowstate import FlowStateStore, capture_snapshot
        from zeno.memory import Memory

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "flowstate.json"
            memory = Memory(Path(directory) / "zeno.db")
            try:
                thread = memory.create_thread()
                memory.set_active_conversation(thread["id"])
                state = capture_snapshot(memory, profile="business",
                                         group_ids=["g1"], connect_online=["d1"],
                                         processes=["Settings", "Chrome"])
                store = FlowStateStore(path)
                store.save("morning", state)
                store.save("morning", state)  # overwrite allowed
                self.assertEqual(store.list_names(), ["morning"])
                # Move active thread away, then restore brings it back.
                other = memory.create_thread()
                memory.set_active_conversation(other["id"])
                result = store.restore("morning", memory)
                self.assertEqual(result["snapshot"]["processes"], ["Settings", "Chrome"])
                self.assertIn("restored", result["detail"])
                self.assertEqual(memory.active_conversation(), thread["id"])
                with self.assertRaises(KeyError):
                    store.restore("missing", memory)
            finally:
                memory.close()


class HealApplyTests(unittest.TestCase):
    def test_patch_verified_and_rolled_back_on_failure(self):
        import sys as _sys

        from zeno.heal_apply import apply_verified_patch

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "mod.py"
            target.write_text("VALUE = 1\n", encoding="utf-8")
            with patch.object(workstation, "DATA_DIR", root), \
                    patch.object(workstation, "UNDO_FILE", root / "undo.json"):
                ok_res = apply_verified_patch(
                    str(target), "VALUE = 2\n",
                    [_sys.executable, "-c", "import ast; ast.parse(open('x').read()) if False else None"])
                # The test command above is a no-op pass; patch must stick.
                self.assertTrue(ok_res["ok"])
                self.assertEqual(target.read_text(encoding="utf-8"), "VALUE = 2\n")

                bad = apply_verified_patch(
                    str(target), "VALUE = broken(\n",
                    [_sys.executable, "-c", "import sys; sys.exit(3)"])
                self.assertFalse(bad["ok"])
                self.assertTrue(bad["rolled_back"])
                self.assertEqual(target.read_text(encoding="utf-8"), "VALUE = 2\n")


if __name__ == "__main__":
    unittest.main()
