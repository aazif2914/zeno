import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from zeno import space_cleaner, workstation


class SpaceCleanerTests(unittest.TestCase):
    def test_changed_file_stops_the_reviewed_batch(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "previewed.bin"
            target.write_bytes(b"sample")
            os.utime(target, (100, 100))
            reviewed = space_cleaner.scan([root], older_than_days=0, min_bytes=1)["files"]
            target.write_bytes(b"changed sample")
            with patch.object(workstation, "undoable_delete") as delete:
                result = space_cleaner.clean_reviewed(reviewed)
            self.assertFalse(result["ok"])
            self.assertIn("stale", result["detail"])
            delete.assert_not_called()

    def test_scan_finds_old_big_files_only(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            old = root / "old-junk.bin"
            old.write_bytes(b"x" * 5000)
            old_time = time.time() - 20 * 86400
            os.utime(old, (old_time, old_time))
            fresh = root / "fresh.bin"
            fresh.write_bytes(b"y" * 5000)

            plan = space_cleaner.scan([root], older_than_days=14, min_bytes=1000)
            self.assertEqual(plan["count"], 1)
            self.assertEqual(plan["files"][0]["path"], str(old))

    def test_clean_dry_run_then_confirmed_trash_and_undo(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "junk.tmp"
            target.write_bytes(b"z" * 2048)
            with patch.object(workstation, "DATA_DIR", root), \
                    patch.object(workstation, "UNDO_FILE", root / "undo.json"):
                dry = space_cleaner.clean([str(target)], confirmed=False)
                self.assertTrue(dry["dry_run"])
                self.assertTrue(target.exists())

                res = space_cleaner.clean([str(target)], confirmed=True)
                self.assertTrue(res["ok"])
                self.assertFalse(target.exists())
                self.assertTrue(workstation.undo_last()["ok"])
                self.assertEqual(target.read_bytes(), b"z" * 2048)


if __name__ == "__main__":
    unittest.main()
