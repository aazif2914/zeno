"""Desktop shell: launch the dashboard in one native ZENO window.

The HTTP server runs behind the scenes on localhost. It normally uses an
ephemeral port, but a Phone PA callback proxy can use a fixed port.
The operator only sees a single app
window — no separate Chrome tab. When pywebview or its WebView2 runtime is
unavailable, this falls back to serving the same dashboard in the browser.
"""
from __future__ import annotations

import os
import threading
import time
import sys

from .config import ASSET_ROOT
from .dashboard import serve_async

TITLE = "ZENO"
DEFAULT_SIZE = (1080, 660)
MIN_SIZE = (720, 460)


def _safe_shutdown(server) -> None:
    try:
        server.shutdown()
    except Exception:
        pass
    try:
        server.server_close()
    except Exception:
        pass


def _wait_forever(server) -> int:
    """Fallback when no desktop runtime exists: keep serving until Ctrl+C."""
    print(f"ZENO dashboard: http://127.0.0.1:{server.server_port}  (Ctrl+C to stop)")
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        pass
    finally:
        _safe_shutdown(server)
    return 0


def _start_scheduler_thread(brain) -> None:
    from .scheduler import daemon

    threading.Thread(
        target=daemon,
        kwargs={"memory": brain.memory, "interval_s": 60, "brain": brain},
        daemon=True,
    ).start()


def _icon_path() -> str | None:
    icon = ASSET_ROOT / "assets" / "zeno.ico"
    return str(icon) if icon.exists() else None


class DesktopWindows:
    """Bridge for switching between Zeno's main window and compact dock."""

    def __init__(self, webview, url: str):
        self._webview = webview
        self._url = url
        self._main = None
        self._dock = None
        self._overlay = None
        self._cursor_until = 0.0
        self._cursor_moved = 0.0
        self._lock = threading.RLock()

    def show_compact(self) -> bool:
        with self._lock:
            if self._dock is None:
                window = self._webview.create_window(
                    "Zeno dock", self._url + "#dock", width=460, height=300,
                    min_size=(340, 215), on_top=True, background_color="#090e13",
                    text_select=True, js_api=self,
                )
                if window is None:
                    return False
                self._dock = window

                def closed():
                    with self._lock:
                        if self._dock is window:
                            self._dock = None

                window.events.closed += closed
            else:
                self._dock.show()
        return True

    def show_overlay(self) -> bool:
        with self._lock:
            if self._overlay is not None:
                self._overlay.show()
                return True
            window = self._webview.create_window(
                "Zeno overlay", self._url + "#overlay", width=400, height=210,
                min_size=(320, 175), on_top=True, background_color="#090e13",
                js_api=self,
            )
            if window is None:
                return False
            self._overlay = window

            def closed():
                with self._lock:
                    if self._overlay is window:
                        self._overlay = None

            window.events.closed += closed
            return True

    def enable_cursor(self, enabled: bool) -> bool:
        if type(enabled) is not bool or sys.platform != "win32":
            return False
        with self._lock:
            self._cursor_until = time.monotonic() + 120 if enabled else 0.0
        return enabled

    def move_cursor(self, x, y) -> bool:
        if sys.platform != "win32" or type(x) not in (float, int) or type(y) not in (float, int):
            return False
        if not (0 <= x <= 1 and 0 <= y <= 1):
            return False
        import ctypes

        user = ctypes.windll.user32
        with self._lock:
            now = time.monotonic()
            if user.GetAsyncKeyState(0x77) & 0x8000:  # F8 always releases the cursor
                self._cursor_until = 0.0
            if self._cursor_until <= now:
                return False
            if now - self._cursor_moved >= 0.045:
                self._cursor_moved = now
                user.SetCursorPos(int(x * (user.GetSystemMetrics(0) - 1)),
                                  int(y * (user.GetSystemMetrics(1) - 1)))
        return True

    def show_main(self) -> bool:
        if self._main is None:
            return False
        self._main.show()
        self._main.restore()
        return True

    def _close_dock(self) -> None:
        with self._lock:
            windows = (self._dock, self._overlay)
            self._dock = self._overlay = None
            self._cursor_until = 0.0
        for window in windows:
            if window is not None:
                window.destroy()


def run_desktop(brain, *, width: int = DEFAULT_SIZE[0], height: int = DEFAULT_SIZE[1],
                start_scheduler: bool = True, _webview=None) -> int:
    """Serve the dashboard inside one native window; block until it closes."""
    if start_scheduler:
        _start_scheduler_thread(brain)
    server = serve_async(brain, port=int(os.environ.get("ZENO_PHONE_APPROVAL_PORT") or 0))
    url = f"http://127.0.0.1:{server.server_port}/"

    webview = _webview
    if webview is None:
        try:
            import webview
        except Exception as exc:  # noqa: BLE001 - desktop shell is optional
            print(f"Desktop window unavailable ({exc}); opening the browser dashboard instead.")
            return _wait_forever(server)
    if webview is False:
        return _wait_forever(server)

    windows = DesktopWindows(webview, url)
    try:
        window = webview.create_window(
            TITLE, url,
            width=width, height=height, min_size=MIN_SIZE,
            maximized=(width, height) == DEFAULT_SIZE,
            background_color="#090e13", text_select=True, js_api=windows,
        )
    except Exception as exc:  # noqa: BLE001
        print(f"Desktop window could not start ({exc}); opening the browser dashboard instead.")
        return _wait_forever(server)
    if window is None:
        return _wait_forever(server)

    windows._main = window

    if sys.platform == "win32" and _webview is None:
        # pywebview's synchronous before_show hook runs on the WinForms UI thread.
        def _install_minimized_icon():
            from .mini_orb import install

            install(window.native)

        window.events.before_show += _install_minimized_icon

    def _on_closed():
        def cleanup():
            try:
                windows._close_dock()
            finally:
                _safe_shutdown(server)

        threading.Thread(target=cleanup, daemon=True).start()

    try:
        window.events.closed += _on_closed
    except Exception:
        pass
    try:
        webview.start(debug=False, icon=_icon_path())
    finally:
        _safe_shutdown(server)
    return 0
