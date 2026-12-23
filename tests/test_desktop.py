"""Desktop-shell regressions: one app window, browser only as fallback."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.parse import urlparse

import main as app_main
from zeno import desktop
from zeno.memory import Memory


class _FakeEvent:
    def __init__(self):
        self.handlers = []

    def __iadd__(self, handler):
        self.handlers.append(handler)
        return self


class _FakeWindow:
    def __init__(self):
        self.events = Mock(closed=_FakeEvent())


class _FakeWebview:
    def __init__(self):
        self.created = None
        self.started = None
        self.window = _FakeWindow()

    def create_window(self, title, url, **kwargs):
        self.created = {"title": title, "url": url, "kwargs": kwargs}
        return self.window

    def start(self, debug=False, icon=None):
        self.started = {"debug": debug, "icon": icon}


class DesktopShellTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.memory = Memory(Path(self.temp.name) / "desktop.db")
        self.brain = Mock(memory=self.memory)

    def tearDown(self):
        self.memory.close()
        self.temp.cleanup()

    def test_run_desktop_uses_one_window_on_ephemeral_port(self):
        fake = _FakeWebview()
        with patch.object(desktop, "_start_scheduler_thread") as scheduler:
            result = desktop.run_desktop(self.brain, start_scheduler=True, _webview=fake)
        self.assertEqual(result, 0)
        scheduler.assert_called_once_with(self.brain)
        self.assertEqual(fake.created["title"], "ZENO")
        parsed = urlparse(fake.created["url"])
        self.assertEqual((parsed.hostname, parsed.path), ("127.0.0.1", "/"))
        self.assertNotEqual(parsed.port, 8765)  # internal only; nothing to type
        self.assertEqual(fake.created["kwargs"]["min_size"], desktop.MIN_SIZE)
        self.assertEqual(fake.started["debug"], False)
        self.assertEqual(len(fake.window.events.closed.handlers), 1)

    def test_run_desktop_falls_back_to_browser_when_runtime_missing(self):
        with patch.object(desktop, "_wait_forever", return_value=0) as wait:
            result = desktop.run_desktop(self.brain, start_scheduler=False, _webview=False)
        self.assertEqual(result, 0)
        wait.assert_called_once()

    def test_main_default_and_app_route_to_desktop(self):
        brain = Mock()
        with patch.object(app_main, "Brain", return_value=brain), \
             patch.object(app_main, "open_workspace_memory"), \
             patch.object(app_main, "_launch_desktop", return_value=0) as launch:
            self.assertEqual(app_main.main([]), 0)
            launch.assert_called_once_with(brain, [])
            launch.reset_mock()
            self.assertEqual(app_main.main(["app", "--no-scheduler"]), 0)
            launch.assert_called_once_with(brain, ["--no-scheduler"])

    def test_asset_root_serves_bundled_assets_in_source_layout(self):
        from zeno.config import ASSET_ROOT
        self.assertTrue((ASSET_ROOT / "assets" / "logo.png").is_file())
        self.assertTrue((ASSET_ROOT / "assets" / "zeno.ico").is_file())

    def test_main_dashboard_and_chat_stay_explicit(self):
        brain = Mock()
        with patch.object(app_main, "Brain", return_value=brain), \
             patch.object(app_main, "open_workspace_memory"), \
             patch.object(app_main, "_start_companion") as companion, \
             patch("zeno.dashboard.serve") as serve:
            self.assertEqual(app_main.main(["dashboard"]), 0)
            serve.assert_called_once_with(brain, port=8765)
            companion.assert_called_once_with(brain)
        with patch.object(app_main, "Brain", return_value=brain), \
             patch.object(app_main, "open_workspace_memory"), \
             patch.object(app_main, "repl", return_value=7) as repl:
            self.assertEqual(app_main.main(["chat"]), 7)
            repl.assert_called_once_with(brain)


if __name__ == "__main__":
    unittest.main()
