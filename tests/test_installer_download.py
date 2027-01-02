import unittest
from pathlib import Path
from unittest.mock import patch

from zeno import updater


class InstallerDownloadTests(unittest.TestCase):
    def test_windows_without_git_points_to_the_latest_installer(self):
        with patch.object(updater, "ROOT") as root, patch.object(updater, "os") as platform, \
                patch.object(updater.subprocess, "run") as run:
            root.__truediv__.return_value.exists.return_value = False
            platform.name = "nt"
            result = updater.apply_update()
        run.assert_not_called()
        self.assertFalse(result["ok"])
        self.assertEqual(result["url"], "https://github.com/aazif2914/zeno/releases/latest/download/ZenoSetup-x64.exe")
        self.assertIn(result["url"], result["detail"])
        self.assertNotIn(".zip", result["detail"].lower())
        for name in ("README.md", "INSTALL-WINDOWS.txt"):
            text = (Path(__file__).resolve().parents[1] / name).read_text(encoding="utf-8")
            self.assertIn(result["url"], text)
            self.assertNotIn("Zeno-Windows-x64.zip", text)
