"""Exercise a copied Windows build using a loopback OpenCode fixture and empty state."""
import ctypes
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import psutil
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from zeno.browser_profile import chrome_executable
from zeno.config import KEY_PROVIDERS


class Model(BaseHTTPRequestHandler):
    prompted = False

    def log_message(self, *args):
        pass

    def send(self, result):
        data = json.dumps(result).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path.endswith("/message"):
            text = json.dumps({"tool": "desktop_control", "arguments": {"do": "wait", "seconds": 1}})
            self.send([{"info": {"role": "assistant"}, "parts": [{"type": "text", "text": text}]}])
        else:
            self.send({"ok": True})

    def do_POST(self):
        data = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        if self.path.endswith("/message"):
            Model.prompted = b"desktop_control" in data
        self.send({"id": "demo"})

    def do_DELETE(self):
        self.send({})


def native_window(pid):
    user = ctypes.windll.user32
    windows = []
    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def on_window(hwnd, param):
        owner = ctypes.c_ulong()
        user.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid:
            title = ctypes.create_unicode_buffer(100)
            user.GetWindowTextW(hwnd, title, 100)
            if title.value.upper() == "ZENO":
                windows.append(hwnd)
        return True
    user.EnumWindows(on_window, 0)
    return windows[0] if windows else None


def test_package(package, folder, port):
    home = folder / "Zeno"
    shutil.copytree(package, home)
    (home / "config").mkdir(exist_ok=True)
    (home / "config/config.json").write_text(json.dumps({
        "mode": "local", "free_models": ["preview-fixture"], "boot_greeting": False,
        "local_url": f"http://127.0.0.1:{port}",
        "companion": {"mic_enabled": False, "always_listening": False, "voice_replies": False}
    }))
    env = dict(os.environ, LOCALAPPDATA=str(folder/"isolated-state"), ZENO_SKIP_STAR_NOTICE="1", WEBVIEW2_USER_DATA_FOLDER=str(folder / "webview"))
    for _, names in KEY_PROVIDERS:
        for key in names:
            env.pop(key, None)
    proc = subprocess.Popen([str(home / "Zeno.exe"), "app", "--no-scheduler"], cwd=home, env=env)
    try:
        app = psutil.Process(proc.pid)
        for _ in range(180):
            ports = [c.laddr.port for c in app.net_connections("tcp")
                     if c.status == "LISTEN" and c.laddr.ip == "127.0.0.1"]
            if ports and native_window(proc.pid):
                break
            time.sleep(.25)
        else:
            raise RuntimeError("No native Zeno window and local server")
        scratch_db = folder / "isolated-state/Zeno/data/zeno.db"
        if not scratch_db.is_file():
            raise RuntimeError("Test DB was not isolated")
        print("Native window, isolated database and server opened", flush=True)
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, executable_path=chrome_executable())
            page = browser.new_page(viewport={"width":1366, "height":768})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            base = f"http://127.0.0.1:{ports[0]}"
            page.goto(base)
            page.wait_for_function("document.body.dataset.state==='online'")
            page.locator("#presence-detail").filter(has_text="Mic is off").wait_for()
            assert page.locator("#speak-now").is_disabled()
            for w,h in [(1366,768),(1093,614),(911,512),(390,844)]:
                page.set_viewport_size({"width":w,"height":h})
                assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
                page.locator("#right-toggle").click()
                scroll = page.locator(".overview-scroll")
                scroll.focus()
                page.keyboard.press("End")
                page.wait_for_function("""() => {
                  const s=document.querySelector('.overview-scroll');
                  return s.scrollHeight-s.clientHeight-s.scrollTop<2;
                }""")
                page.keyboard.press("Escape")
            page.set_viewport_size({"width":1366, "height":768})
            page.mouse.move(620,275)
            page.mouse.click(660,270)
            page.evaluate("eventSource.close()")
            for phase in ("listening","thinking","speaking"):
                page.evaluate("phase => applyMicStream({phase,level:.7,speech_level:.8})",phase)
                page.wait_for_timeout(240)
                assert page.locator("body").get_attribute("data-state")==phase
                assert page.locator("#presence-core").evaluate("c=>c.width>0 && c.height>0")
            page.reload()
            page.wait_for_function("document.body.dataset.state==='online'")
            page.wait_for_timeout(300)
            page.locator("#transcript-open").click()
            page.locator("#q").fill("Could you wait one second on my desktop?")
            page.locator("#q").press("Enter")
            page.wait_for_function("document.querySelector('#route-caption').textContent==='In progress'")
            page.locator(".turn-receipt").filter(has_text="Waiting for approval").first.wait_for()
            assert Model.prompted
            page.locator('.turn-receipt a[href="#approvals"]').click()
            page.wait_for_url("**/#approvals")
            page.get_by_role("button",name="Decline").click(timeout=7000)
            page.locator("#approval-result").filter(has_text="Denied").wait_for()
            page.goto(base+"/#home")
            page.locator("#transcript-open").click()
            page.locator("#q").fill("Please wait one second on my desktop.")
            page.locator("#q").press("Enter")
            page.locator('.turn-receipt [data-outcome="waiting_approval"]').last.wait_for()
            page.locator('.turn-receipt a[href="#approvals"]').last.click()
            page.locator("#approvals").get_by_text("wait 1s",exact=True).wait_for()
            if page.locator("#approvals .item-row").count() != 1:
                raise RuntimeError("Unexpected additional approvals")
            page.get_by_role("button",name="Approve & execute").click()
            page.locator("#approval-result").filter(has_text="performed wait").wait_for(timeout=8000)
            page.goto(base+"/#models")
            page.locator("#last-model").get_by_text("preview-fixture").wait_for()
            assert not errors, errors
            print("Packaged dashboard, scroll, sphere phases, mute, model activity and both approval decisions passed")
            browser.close()
    finally:
        hwnd = native_window(proc.pid)
        if hwnd:
            ctypes.windll.user32.PostMessageW(hwnd, 0x10, 0, 0)
        try:
            proc.wait(10)
        except subprocess.TimeoutExpired:
            proc.terminate()
            proc.wait(5)


if __name__ == "__main__":
    server = ThreadingHTTPServer(("127.0.0.1",0), Model)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            test_package(Path(sys.argv[1]).resolve(), Path(tmp), server.server_port)
    finally:
        server.shutdown()
        server.server_close()

