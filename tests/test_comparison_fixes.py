"""Regressions from the four-assistant comparison, with no paid calls."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from zeno import procedures
from zeno.memory import Memory

from zeno.providers import router


class WebsiteRouting(unittest.TestCase):
    def test_site_intent(self):
        for prompt in ("build a site", "Could you create a web site for my store?",
                       "make me a landing page", "Build an ecommerce site", "build a website"):
            with self.subTest(prompt=prompt):
                self.assertEqual(router.routing_purpose(prompt), "complex")
                self.assertEqual(router.classify_complexity(prompt)["tier"], "coding")

    def test_near_misses(self):
        for prompt in ("visit this site", "write copy for my site", "build a construction site",
                       "build a site map", "make a site visit", "where is the building site?"):
            with self.subTest(prompt=prompt):
                self.assertEqual(router.routing_purpose(prompt), "chat")


class FixExport(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.mem = Memory(root / "test.db")
        self.addCleanup(self.mem.close)
        self.folder = root / "exports"
        self.rows = [{"task_type": "windows.buttons", "prior_label": "Réessayer"}]

    def test_empty_and_collision(self):
        with self.assertRaisesRegex(ValueError, "No learned fixes"):
            procedures.export_file(self.mem)
        self.assertFalse(self.folder.exists())
        with patch.object(procedures, "export_sanitized", return_value=self.rows), \
                patch.object(procedures.secrets, "token_hex", return_value="frozen"):
            path = Path(procedures.export_file(self.mem)["path"])
            self.assertEqual(json.loads(path.read_text("utf8")), self.rows)
            path.write_bytes(b"owner file")
            with self.assertRaises(FileExistsError):
                procedures.export_file(self.mem)
            self.assertEqual(path.read_bytes(), b"owner file")
            self.assertEqual(list(self.folder.iterdir()), [path])

    def test_write_and_readback_failures(self):
        with patch.object(procedures, "export_sanitized", return_value=self.rows):
            with patch("zeno.procedures.os.fsync", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    procedures.export_file(self.mem)
            self.assertFalse(list(self.folder.iterdir()))
            with patch.object(Path, "open", side_effect=PermissionError("read refused")):
                with self.assertRaises(OSError):
                    procedures.export_file(self.mem)
