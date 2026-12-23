"""Mesh peer client: one Zeno PC delegating tasks to another Zeno PC.

The peer is just an authenticated Connect device with mesh_task/mesh_result
envelopes — so pairing, tiers, TLS pinning, and audit all reuse the gateway
machinery instead of a second ad-hoc protocol.
"""
from __future__ import annotations

import base64
import hashlib
import json
import secrets
import socket
import ssl
import threading
from urllib.parse import urlsplit

from . import protocol


class MeshPeer:
    def __init__(self, url: str, token: str, *, fingerprint: str = ""):
        self.url = url
        self.token = token
        self.fingerprint = fingerprint.lower()
        self.sock: socket.socket | None = None
        self.reader: protocol.SocketBuffer | None = None
        self.thread: threading.Thread | None = None
        self.lock = threading.Lock()
        self.pending: dict[str, dict] = {}
        self.auth_event = threading.Event()
        self.auth_error = ""

    def connect(self, timeout: float = 15.0) -> None:
        parts = urlsplit(self.url)
        host = parts.hostname or "127.0.0.1"
        port = parts.port or 8767
        raw = socket.create_connection((host, port), timeout=timeout)
        if parts.scheme == "wss":
            if self.fingerprint:
                ctx = ssl.create_default_context()
                ctx.check_hostname = False
                ctx.verify_mode = ssl.CERT_NONE
                sock = ctx.wrap_socket(raw, server_hostname=host)
                peer_der = sock.getpeercert(binary_form=True)
                actual = hashlib.sha256(peer_der).hexdigest() if peer_der else ""
                if actual != self.fingerprint:
                    raw.close()
                    raise ConnectionError("peer TLS fingerprint mismatch")
            else:
                ctx = ssl.create_default_context()
                sock = ctx.wrap_socket(raw, server_hostname=host)
        else:
            sock = raw
        self.sock = sock
        self.reader = protocol.SocketBuffer(sock)
        key = base64.b64encode(secrets.token_bytes(16)).decode("ascii")
        request = (
            f"GET {parts.path or '/connect'} HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n"
            "Upgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n"
        )
        sock.sendall(request.encode("ascii"))
        head = self.reader.read_until(b"\r\n\r\n", 16384).decode("iso-8859-1")
        if not head.startswith("HTTP/1.1 101"):
            raise ConnectionError(f"handshake refused: {head.splitlines()[0] if head else 'empty'}")
        self.thread = threading.Thread(target=self._read_loop, daemon=True, name="zeno-mesh")
        self.thread.start()
        self._send(protocol.build("auth", {"token": self.token}))
        if not self.auth_event.wait(timeout):
            raise TimeoutError("peer did not answer auth")
        if self.auth_error:
            raise PermissionError(self.auth_error)

    def _send(self, obj: dict) -> None:
        if self.sock is None:
            raise ConnectionError("mesh peer not connected")
        self.sock.sendall(protocol.encode_frame(json.dumps(obj), protocol.OP_TEXT, mask=True))

    def _read_loop(self) -> None:
        frag = bytearray()
        fragging = False
        try:
            while True:
                fin, opcode, data = protocol.read_frame(self.reader, require_masked=False)
                if opcode == protocol.OP_PING:
                    self.sock.sendall(protocol.encode_frame(b"", protocol.OP_PONG, mask=True))
                    continue
                if opcode == protocol.OP_CLOSE:
                    break
                if opcode == protocol.OP_CONT:
                    if not fragging:
                        break
                    frag.extend(data)
                    if not fin:
                        continue
                    data = bytes(frag)
                    frag, fragging = bytearray(), False
                elif opcode in (protocol.OP_TEXT, protocol.OP_BINARY):
                    if not fin:
                        frag, fragging = bytearray(data), True
                        continue
                else:
                    continue
                try:
                    env = protocol.validate_envelope(json.loads(data.decode("utf-8")))
                except (ValueError, UnicodeDecodeError):
                    continue
                self._dispatch(env)
        except (OSError, ValueError, ConnectionError):
            pass
        finally:
            with self.lock:
                for slot in self.pending.values():
                    slot["result"] = {"ok": False, "error": "peer disconnected"}
                    slot["event"].set()
                self.pending.clear()
            self.auth_event.set()

    def _dispatch(self, env: dict) -> None:
        mtype, payload, rid = env["type"], env["payload"], env["request_id"]
        if mtype == "auth_ok":
            self.auth_event.set()
            return
        if mtype == "error":
            if not self.auth_event.is_set():
                self.auth_error = str(payload.get("error") or "auth failed")
                self.auth_event.set()
                return
            with self.lock:
                slot = self.pending.pop(rid, None)
            if slot:
                slot["result"] = {"ok": False, "error": str(payload.get("error") or "peer error")}
                slot["event"].set()
            return
        if mtype == "mesh_result":
            with self.lock:
                slot = self.pending.pop(rid, None)
            if slot:
                slot["result"] = payload
                slot["event"].set()

    def task(self, text: str, timeout: float = 120.0) -> dict:
        rid = secrets.token_hex(8)
        done = threading.Event()
        slot = {"event": done, "result": None}
        with self.lock:
            self.pending[rid] = slot
        try:
            self._send(protocol.build("mesh_task", {"task": text}, rid))
            if not done.wait(timeout):
                return {"ok": False, "error": "mesh task timed out"}
            return slot["result"] or {"ok": False, "error": "no result"}
        finally:
            with self.lock:
                self.pending.pop(rid, None)

    def close(self) -> None:
        if self.sock is not None:
            try:
                self.sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                self.sock.close()
            except OSError:
                pass
            self.sock = None
