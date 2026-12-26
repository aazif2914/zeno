"""Short-lived, explicitly started LAN download of the bundled Android app."""
import base64
import hashlib
import io
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import discovery


class ApkShare:
    def __init__(self, apk):
        self.apk = apk
        self.lock = threading.RLock()
        self.server = None

    def stop(self, expected=None):
        with self.lock:
            if self.server and (expected is None or self.server is expected):
                self.timer.cancel()
                self.server.shutdown()
                self.server.server_close()
                self.server = None

    def start(self, address, ttl=300):
        import qrcode
        if address not in discovery.lan_addresses():
            raise ValueError("Choose this computer's Wi-Fi address first.")
        if not self.apk.is_file():
            raise ValueError("Android app missing. Install the desktop package with Zeno Connect or build the Android APK.")
        payload = self.apk.read_bytes()
        path = "/" + secrets.token_urlsafe(24) + "/Zeno-Connect.apk"
        deadline = time.monotonic() + ttl

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_HEAD(self):
                self.do_GET()

            def do_GET(self):
                if (self.path != path or self.headers.get("Host") != host
                        or time.monotonic() >= deadline or share.server is not self.server):
                    return self.send_error(404)
                self.send_response(200)
                self.send_header("Content-Type", "application/vnd.android.package-archive")
                self.send_header("Content-Disposition", 'attachment; filename="Zeno-Connect.apk"')
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                if self.command == "GET":
                    self.wfile.write(payload)

        share = self
        with self.lock:
            self.stop()
            server = ThreadingHTTPServer((address, 0), Handler)
            host = "%s:%d" % server.server_address
            url = "http://" + host + path
            buf = io.BytesIO()
            try:
                qrcode.make(url).save(buf, format="PNG")
            except Exception:
                server.server_close()
                raise
            self.server = server
            self.timer = threading.Timer(ttl, self.stop, args=(server,))
            self.timer.daemon = True
            threading.Thread(target=server.serve_forever, args=(0.1,), daemon=True).start()
            self.timer.start()
            return dict(url=url, qr=base64.b64encode(buf.getvalue()).decode(),
                        sha256=hashlib.sha256(payload).hexdigest(), expires_s=ttl)
