"""Zeno Connect gateway: authenticated WebSocket server on the LAN.

One thread per connection (the existing phone_companion threading model),
so there are no cross-event-loop futures. Security invariants, learned from
the Brahma Connect audit:

- unauthenticated connections may only send `pair`/`auth`, then are closed;
- RESULT frames are matched by request_id AND the owning connection's
  device (a payload-supplied device_id is never trusted);
- re-registering a device never lets a stale socket unregister the live one;
- PC->phone commands pass policy.authorize() (tier + approval) server-side;
- admin operations (forget/tier/execute) are only callable in-process by
  the dashboard, which itself is localhost + per-launch token gated.
"""
from __future__ import annotations

import base64
import hashlib
import json
import secrets
import socket
import socketserver
import ssl
import subprocess
import threading
import time
from collections import deque
from io import BytesIO
from pathlib import Path

from . import discovery, policy, protocol
from .pairing import PAIRING_TTL_S, PairingManager
from .registry import DeviceRegistry

DEFAULT_PORT = 8767
_CHATP_MAX = 1500

_SW_JS = """
const CACHE = 'zeno-connect-v1';
self.addEventListener('install', (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(['/mobile', '/'])));
  self.skipWaiting();
});
self.addEventListener('activate', (e) => { e.waitUntil(self.clients.claim()); });
self.addEventListener('fetch', (e) => {
  if (e.request.method !== 'GET') return;
  e.respondWith(fetch(e.request).catch(() => caches.match(e.request)));
});
"""


class _Conn:
    def __init__(self, gateway, sock):
        self.gateway = gateway
        self.sock = sock
        self.send_lock = threading.Lock()
        self.device = None  # registry record once authenticated

    def send(self, obj: dict) -> None:
        data = protocol.encode_frame(json.dumps(obj))
        with self.send_lock:
            self.sock.sendall(data)

    def send_frame(self, opcode: int, data: bytes = b"") -> None:
        frame = protocol.encode_frame(data, opcode)
        with self.send_lock:
            self.sock.sendall(frame)

    def close(self) -> None:
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass


class _Server(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = True


class ConnectGateway:
    def __init__(self, devices_file: Path | None = None, *, chat_handler=None,
                 admin_token: str = ""):
        self.devices_file = devices_file
        self.registry = DeviceRegistry(devices_file)
        self.pairing = PairingManager()
        self.chat_handler = chat_handler  # (device_record, text) -> reply str
        self.companion = None
        self.event_handler = None  # (device_record, payload) -> None, wired by dashboard
        self.mesh_handler = None   # (device_record, payload) -> result dict, wired by dashboard
        self.admin_token = admin_token or secrets.token_urlsafe(16)
        self.lock = threading.RLock()
        self.chat_slot = threading.Lock()
        self.conns: dict[str, _Conn] = {}
        self.pending: dict[str, dict] = {}
        self.audit: deque = deque(maxlen=200)
        self.server: _Server | None = None
        self.thread = None
        self.mdns = None
        self.address = ""
        self.port = 0
        self.tls = False
        self.fingerprint = ""
        self._cert_dir = (devices_file.parent / "connect-tls") if devices_file else None

    # -- audit -------------------------------------------------------------
    def _audit(self, event: str, device_id: str = "", detail: str = "") -> None:
        with self.lock:
            self.audit.append({"ts": int(time.time()), "event": event,
                               "device_id": device_id, "detail": detail[:200]})

    def audit_log(self) -> list[dict]:
        with self.lock:
            return list(self.audit)

    def _ensure_tls(self):
        """Create a per-profile identity for pinned TLS without an external CLI."""
        if self._cert_dir is None:
            return None, ""
        try:
            self._cert_dir.mkdir(parents=True, exist_ok=True)
            cert = self._cert_dir / "cert.pem"
            key = self._cert_dir / "key.pem"
            if not (cert.exists() and key.exists()):
                from datetime import datetime, timedelta, timezone
                from cryptography import x509
                from cryptography.hazmat.primitives import hashes, serialization
                from cryptography.hazmat.primitives.asymmetric import rsa
                private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
                name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "ZenoConnect")])
                now = datetime.now(timezone.utc)
                identity = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
                            .public_key(private.public_key()).serial_number(x509.random_serial_number())
                            .not_valid_before(now - timedelta(minutes=5))
                            .not_valid_after(now + timedelta(days=3650)).sign(private, hashes.SHA256()))
                key.write_bytes(private.private_bytes(serialization.Encoding.PEM,
                                serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
                key.chmod(0o600)
                cert.write_bytes(identity.public_bytes(serialization.Encoding.PEM))
            pem = cert.read_text(encoding="utf-8")
            der = ssl.PEM_cert_to_DER_cert(pem)
            fingerprint = hashlib.sha256(der).hexdigest()
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(certfile=str(cert), keyfile=str(key))
            return ctx, fingerprint
        except Exception:
            return None, ""

    # -- lifecycle -----------------------------------------------------------
    def start(self, address=None, *, reconnect=False, port=DEFAULT_PORT,
              allow_loopback=False, use_tls=True):
        addresses = discovery.lan_addresses()
        if allow_loopback:
            addresses = addresses + ["127.0.0.1"]
        address = address or (addresses[0] if addresses else None)
        if address not in addresses:
            raise ValueError("Connect the PC to Wi-Fi and choose its local address.")
        with self.lock:
            if self.server is not None and self.address != address:
                raise ValueError("Stop Connect before switching the network adapter.")
            if reconnect and len(self.registry) == 0:
                raise ValueError("Pair a phone before resuming access.")
            if not reconnect:
                import qrcode  # fail before binding anything if the dep is missing
            if self.server is None:
                ctx, fingerprint = (self._ensure_tls() if use_tls else (None, ""))
                if use_tls and ctx is None:
                    raise ValueError("Cannot load the pairing certificate. Check profile permissions and the cryptography package.")
                self.tls = ctx is not None
                self.fingerprint = fingerprint
                try:
                    server = _Server((address, port), self._make_handler())
                except OSError as error:
                    raise ValueError(
                        f"Connect could not open port {port} on this adapter.") from error
                if ctx is not None:
                    server.socket = ctx.wrap_socket(server.socket, server_side=True)
                self.server = server
                self.address, self.port = server.server_address
                self.thread = threading.Thread(
                    target=server.serve_forever, daemon=True, name="zeno-connect")
                self.thread.start()
                self.mdns = discovery.announce(self.address, self.port)
                self._audit("started", detail=f"{self.address}:{self.port} tls={self.tls}")
            if reconnect:
                return self.status()
            code = self.pairing.begin()
            scheme = "wss" if self.tls else "ws"
            url = f"{scheme}://{self.address}:{self.port}/connect#pair={code}"
            if self.fingerprint:
                url += f"&fp={self.fingerprint}"
            portal_scheme = "https" if self.tls else "http"
            portal_url = f"{portal_scheme}://{self.address}:{self.port}/mobile#pair={code}"
            if self.fingerprint:
                portal_url += f"&fp={self.fingerprint}"
            image = BytesIO()
            qrcode.make(url).save(image, format="PNG")
            result = {"url": url, "portal_url": portal_url,
                      "qr": base64.b64encode(image.getvalue()).decode(),
                      "expires_s": PAIRING_TTL_S, "tls": self.tls,
                      "fingerprint": self.fingerprint, "port": self.port}
            if use_tls and not self.tls:
                result["warning"] = ("TLS unavailable (openssl not found); running "
                                     "cleartext on this trusted LAN only.")
            return result

    def stop(self) -> None:
        with self.lock:
            server, self.server = self.server, None
            conns = list(self.conns.values())
            if self.mdns is not None:
                self.mdns.close()
                self.mdns = None
        for conn in conns:
            conn.close()
        if server is not None:
            server.shutdown()
            server.server_close()
            self._audit("stopped")

    def status(self) -> dict:
        with self.lock:
            return {
                "active": self.server is not None,
                "address": self.address,
                "port": self.port,
                "tls": self.tls,
                "fingerprint": self.fingerprint,
                "pairing": self.pairing.status(),
                "devices": self.registry.list_devices(),
                "online": sorted(self.conns.keys()),
            }

    # -- admin operations (in-process only; dashboard gates these) ----------
    def forget(self, device_id: str) -> bool:
        removed = self.registry.forget(device_id)
        with self.lock:
            conn = self.conns.get(device_id)
        if conn is not None:
            conn.close()
        if removed:
            self._audit("device_forgotten", device_id)
        return removed

    def set_tier(self, device_id: str, tier: str) -> bool:
        ok = self.registry.set_tier(device_id, tier)
        if ok:
            with self.lock:
                conn = self.conns.get(device_id)
                if conn is not None:
                    conn.device = {**conn.device, "tier": tier}
            self._audit("tier_changed", device_id, tier)
        return ok

    def execute(self, device_id: str, action: str, params: dict | None = None, *,
                approval_granted: bool = False, timeout: float = 30.0) -> dict:
        """Send a command to a paired phone and wait for its RESULT."""
        params = params or {}
        device = self.registry.get(device_id)
        if device is None:
            raise ValueError("Unknown device.")
        allowed, reason = policy.authorize(device["tier"], action, approval_granted)
        if not allowed:
            raise PermissionError(reason)
        params = policy.coerce_params(action, params)
        missing = policy.missing_params(action, params)
        if missing:
            raise ValueError(f"Missing parameters for {action}: {', '.join(missing)}")
        with self.lock:
            conn = self.conns.get(device_id)
        if conn is None:
            raise ConnectionError("Device is offline.")
        request_id = secrets.token_hex(8)
        done = threading.Event()
        slot = {"event": done, "device_id": device_id, "result": None}
        with self.lock:
            self.pending[request_id] = slot
        try:
            conn.send(protocol.build("execute", {"action": action, "params": params},
                                     request_id))
            self._audit("execute", device_id, action)
            if not done.wait(timeout):
                raise TimeoutError(f"Phone did not answer '{action}' in time.")
            return slot["result"] or {"success": False, "error": "no result"}
        finally:
            with self.lock:
                self.pending.pop(request_id, None)

    def push(self, device_id: str, obj: dict) -> bool:
        """Send an unsolicited message to a connected device (e.g. the
        outcome of an approved phone command). Returns False when offline."""
        with self.lock:
            conn = self.conns.get(device_id)
        if conn is None:
            return False
        try:
            conn.send(obj)
        except OSError:
            return False
        self._audit("push", device_id, str(obj.get("type") or ""))
        return True

    # -- chat ------------------------------------------------------------------
    def _default_chat(self, device, text: str) -> str:
        from ..providers.base import reply_budget
        from ..providers.router import call_brain
        with reply_budget(32):
            result = call_brain(text, purpose="chat", text_only=True)
        return str(result.get("content") or "").strip()

    # -- connection handling ---------------------------------------------------
    def _make_handler(self):
        gateway = self

        class Handler(socketserver.BaseRequestHandler):
            def handle(self):
                gateway._handle_conn(self.request)

        return Handler

    def _register(self, conn: _Conn) -> None:
        with self.lock:
            old = self.conns.get(conn.device["id"])
            self.conns[conn.device["id"]] = conn
        if old is not None and old is not conn:
            old.close()

    def _unregister(self, conn: _Conn) -> None:
        if not conn.device:
            return
        with self.lock:
            # Only the live registration may remove itself (stale-socket race fix).
            if self.conns.get(conn.device["id"]) is conn:
                del self.conns[conn.device["id"]]
            for rid, slot in list(self.pending.items()):
                if slot["device_id"] == conn.device["id"]:
                    slot["result"] = {"success": False, "error": "device disconnected"}
                    slot["event"].set()
                    self.pending.pop(rid, None)

    def _handle_conn(self, raw_sock) -> None:
        conn = _Conn(self, raw_sock)
        try:
            raw_sock.settimeout(10)
            reader = protocol.SocketBuffer(raw_sock)
            head = reader.read_until(b"\r\n\r\n", 16384).decode("iso-8859-1")
            lines = head.split("\r\n")
            method_path = lines[0].split(" ") if lines else []
            headers = {}
            for line in lines[1:]:
                if ":" in line:
                    k, v = line.split(":", 1)
                    headers[k.strip().lower()] = v.strip()
            expected_host = f"{self.address}:{self.port}"
            req_path = method_path[1].split("#")[0].split("?")[0] if len(method_path) > 1 else ""
            if (len(method_path) >= 2 and method_path[0] == "GET"
                    and req_path == "/sw.js"
                    and headers.get("upgrade", "").lower() != "websocket"):
                if headers.get("host") != expected_host:
                    raw_sock.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n")
                    return
                body = _SW_JS.encode("utf-8")
                raw_sock.sendall(
                    ("HTTP/1.1 200 OK\r\nContent-Type: application/javascript\r\n"
                     f"Content-Length: {len(body)}\r\n"
                     "Cache-Control: no-store\r\n\r\n").encode("ascii") + body)
                return
            if (len(method_path) >= 2 and method_path[0] == "GET"
                    and req_path in ("/", "/mobile")
                    and headers.get("upgrade", "").lower() != "websocket"):
                if headers.get("host") != expected_host:
                    raw_sock.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n")
                    return
                try:
                    body = (Path(__file__).with_name("portal.html")).read_bytes()
                except OSError:
                    raw_sock.sendall(b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\n\r\n")
                    return
                raw_sock.sendall(
                    ("HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\n"
                     f"Content-Length: {len(body)}\r\n"
                     "Cache-Control: no-store\r\nReferrer-Policy: no-referrer\r\n"
                     "X-Content-Type-Options: nosniff\r\n"
                     "Content-Security-Policy: default-src 'none'; script-src 'unsafe-inline'; "
                     "style-src 'unsafe-inline'; connect-src 'self' ws: wss:; "
                     "frame-ancestors 'none'; base-uri 'none'; form-action 'none'\r\n\r\n"
                     ).encode("ascii") + body)
                return
            if (len(method_path) < 2 or method_path[0] != "GET"
                    or not method_path[1].startswith("/connect")
                    or headers.get("host") != expected_host
                    or headers.get("upgrade", "").lower() != "websocket"
                    or not headers.get("sec-websocket-key")):
                raw_sock.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n")
                return
            accept = protocol.websocket_accept(headers["sec-websocket-key"])
            raw_sock.sendall(
                ("HTTP/1.1 101 Switching Protocols\r\n"
                 "Upgrade: websocket\r\nConnection: Upgrade\r\n"
                 f"Sec-WebSocket-Accept: {accept}\r\n\r\n").encode("ascii"))
            raw_sock.settimeout(60)
            conn.send(protocol.build("hello", {
                "product": "Zeno", "protocol": 2, "tls": self.tls,
                "fingerprint": self.fingerprint}))
            self._read_loop(conn, reader)
        except (OSError, ValueError, ConnectionError):
            pass
        finally:
            self._unregister(conn)
            conn.close()

    def _read_loop(self, conn: _Conn, reader) -> None:
        frag = bytearray()
        fragging = False
        while True:
            try:
                fin, opcode, data = protocol.read_frame(reader)
            except (socket.timeout, TimeoutError):
                if reader.buf:
                    return  # partial frame in flight: cannot resync, close
                conn.send_frame(protocol.OP_PING, b'')  # idle keepalive
                continue
            if opcode == protocol.OP_PING:
                conn.send_frame(protocol.OP_PONG, data)
                continue
            if opcode == protocol.OP_PONG:
                continue
            if opcode == protocol.OP_CLOSE:
                return
            if opcode == protocol.OP_CONT:
                if not fragging:
                    return
                frag.extend(data)
                if len(frag) > protocol.MAX_MESSAGE_BYTES:
                    return
                if not fin:
                    continue
                data = bytes(frag)
                frag, fragging = bytearray(), False
            elif opcode in (protocol.OP_TEXT, protocol.OP_BINARY):
                if not fin:
                    frag, fragging = bytearray(data), True
                    continue
            else:
                return
            if not self._dispatch(conn, data):
                return

    def _dispatch(self, conn: _Conn, data: bytes) -> bool:
        """Handle one complete message. Returns False to close the connection."""
        if len(data) > protocol.MAX_MESSAGE_BYTES:
            return False
        try:
            env = protocol.validate_envelope(json.loads(data.decode("utf-8")))
        except (ValueError, UnicodeDecodeError):
            conn.send(protocol.build("error", {"error": "Invalid message."}))
            return conn.device is not None
        mtype, payload, rid = env["type"], env["payload"], env["request_id"]

        if conn.device is None:
            return self._dispatch_unauthenticated(conn, mtype, payload, rid)
        if mtype != "result" and len(data) > protocol.MAX_CONTROL_BYTES:
            conn.send(protocol.build("error", {"error": "Message too large."}, rid))
            return False

        if mtype in {"inbox", "decision", "call", "voice", "hangup"}:
            if self.companion is None or not isinstance(conn.sock, ssl.SSLSocket):
                conn.send(protocol.build("error", {"error": "Use a secure Connect QR."}, rid))
            else:
                self.companion.receive(conn, mtype, payload)
            return True
        if self.conns.get(conn.device["id"]) is not conn:
            return False
        if mtype == "event":
            handler = getattr(self, "event_handler", None)
            if handler is not None:
                try:
                    handler(conn.device, payload)
                except Exception:
                    pass
            self._audit("event", conn.device["id"], str(payload.get("kind") or ""))
            conn.send(protocol.build("status", {"ok": True}, rid))
            return True
        if mtype == "mesh_task":
            if policy.TIER_RANK.get(conn.device.get("tier", "chat"), -1) < policy.TIER_RANK["control"]:
                conn.send(protocol.build("error", {
                    "error": "Mesh tasks require the control tier on this PC."}, rid))
                return True
            handler = getattr(self, "mesh_handler", None)
            if handler is None:
                conn.send(protocol.build("error", {
                    "error": "Mesh relay is not enabled on this PC."}, rid))
                return True
            self._audit("mesh_task", conn.device["id"],
                        str(payload.get("task") or "")[:80])
            try:
                result = handler(conn.device, payload) or {}
            except Exception as error:  # noqa: BLE001
                result = {"ok": False, "error": str(error)[:200]}
            if not isinstance(result, dict):
                result = {"ok": True, "reply": str(result)}
            conn.send(protocol.build("mesh_result", result, rid))
            return True
        if mtype == "chat":
            return self._handle_chat(conn, payload, rid)
        if mtype == "result":
            self._handle_result(conn, payload, rid)
            return True
        if mtype == "disconnect":
            device_id = conn.device["id"]
            self.registry.forget(device_id)
            self._audit("device_disconnected", device_id)
            conn.send(protocol.build("status", {"ok": True}, rid))
            return False
        if mtype == "ping":
            conn.send(protocol.build("pong", {}, rid))
            return True
        if mtype == "execute":
            conn.send(protocol.build("error", {
                "error": "Phones cannot execute PC commands over Connect; use chat."}, rid))
            return True
        conn.send(protocol.build("error", {"error": f"Unsupported message: {mtype}"}, rid))
        return True

    def _dispatch_unauthenticated(self, conn, mtype, payload, rid) -> bool:
        if mtype == "pair":
            code = str(payload.get("code") or "")
            name = str(payload.get("name") or "Phone")
            if not self.pairing.redeem(code):
                self._audit("pair_failed")
                conn.send(protocol.build("error", {
                    "error": "Code expired, wrong, or already used. "
                             "Generate a new QR on the PC."}, rid))
                return True
            try:
                record, token = self.registry.add(name, tier="chat")
            except ValueError as error:
                conn.send(protocol.build("error", {"error": str(error)}, rid))
                return True
            conn.device = record
            self._register(conn)
            self._audit("device_paired", record["id"], record["name"])
            conn.send(protocol.build("pair_ok", {
                "token": token, "device_id": record["id"],
                "name": record["name"], "tier": record["tier"]}, rid))
            return True
        if mtype == "auth":
            record = self.registry.authenticate(str(payload.get("token") or ""))
            if record is None:
                self._audit("auth_failed")
                conn.send(protocol.build("error", {
                    "error": "Pair this phone again using Add device on the PC."}, rid))
                return False
            conn.device = record
            self._register(conn)
            conn.send(protocol.build("auth_ok", {
                "device_id": record["id"], "name": record["name"],
                "tier": record["tier"]}, rid))
            return True
        conn.send(protocol.build("error", {"error": "Authenticate first."}, rid))
        return False

    def _handle_chat(self, conn, payload, rid) -> bool:
        from ..conversation import private_input
        from ..private_text import mask_secrets
        text = str(payload.get("text") or payload.get("message") or "").strip()
        if not 0 < len(text) <= _CHATP_MAX or private_input(text) or mask_secrets(text) != text:
            conn.send(protocol.build("error", {
                "error": "Enter a short message without keys or PINs."}, rid))
            return True
        if not self.chat_slot.acquire(blocking=False):
            conn.send(protocol.build("error", {
                "error": "Zeno is already answering a Connect request."}, rid))
            return True
        try:
            handler = self.chat_handler or self._default_chat
            reply = str(handler(conn.device, text) or "").strip()
        except Exception:
            reply = ""
        finally:
            self.chat_slot.release()
        if reply:
            conn.send(protocol.build("chat_reply", {"text": reply[:8000]}, rid))
        else:
            conn.send(protocol.build("error", {
                "error": "Zeno’s model did not answer. Check Connections on the PC."}, rid))
        return True

    def _handle_result(self, conn, payload, rid) -> None:
        with self.lock:
            slot = self.pending.get(rid)
            # Bind RESULT to the owning connection's device, never payload claims.
            if slot is None or slot["device_id"] != conn.device["id"]:
                self._audit("foreign_result_ignored", conn.device["id"], rid)
                return
            slot["result"] = {
                "success": bool(payload.get("success")),
                "data": payload.get("data"),
                "error": str(payload.get("error") or ""),
            }
            slot["event"].set()
