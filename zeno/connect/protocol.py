"""Wire protocol for the Zeno Connect gateway (phone <-> PC).

Envelope: {"type": str, "request_id": str, "ts": int, "payload": dict}
Transport is WebSocket (RFC 6455) implemented on the standard library so the
core stays dependency-light. Frames from clients must be masked (RFC6455 §5.1).
"""
from __future__ import annotations

import os
import struct
import time

OP_CONT = 0x0
OP_TEXT = 0x1
OP_BINARY = 0x2
OP_CLOSE = 0x8
OP_PING = 0x9
OP_PONG = 0xA

MAX_CONTROL_BYTES = 65_536        # auth / pair / chat / execute frames
MAX_RESULT_BYTES = 1_000_000      # phone -> PC result frames (file lists etc.)
MAX_MESSAGE_BYTES = MAX_RESULT_BYTES

MESSAGE_TYPES = {
    "hello", "auth", "auth_ok", "pair", "pair_ok", "chat", "chat_reply",
    "execute", "result", "ping", "pong", "status", "disconnect", "error",
    "mesh_task", "mesh_result", "event", "inbox", "decision", "call", "voice", "hangup", "notice", "ring",
}

_WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def websocket_accept(key: str) -> str:
    import base64
    import hashlib
    digest = hashlib.sha1((key + _WS_GUID).encode("ascii")).digest()
    return base64.b64encode(digest).decode("ascii")


class SocketBuffer:
    """Buffered exact reader over a blocking socket (handshake + frames)."""

    def __init__(self, sock):
        self.sock = sock
        self.buf = bytearray()

    def _fill_once(self) -> None:
        chunk = self.sock.recv(4096)
        if not chunk:
            raise ConnectionError("socket closed")
        self.buf.extend(chunk)

    def _fill(self, need: int) -> None:
        while len(self.buf) < need:
            self._fill_once()

    def read_exact(self, n: int) -> bytes:
        self._fill(n)
        out = bytes(self.buf[:n])
        del self.buf[:n]
        return out

    def read_until(self, sep: bytes, limit: int) -> bytes:
        while True:
            idx = self.buf.find(sep)
            if idx != -1:
                end = idx + len(sep)
                out = bytes(self.buf[:end])
                del self.buf[:end]
                return out
            if len(self.buf) > limit:
                raise ValueError("header too large")
            self._fill_once()


def encode_frame(data, opcode: int = OP_TEXT, *, mask: bool = False,
                 mask_key: bytes | None = None) -> bytes:
    if isinstance(data, str):
        data = data.encode("utf-8")
    header = bytearray()
    header.append(0x80 | opcode)
    mask_bit = 0x80 if mask else 0x00
    length = len(data)
    if length < 126:
        header.append(mask_bit | length)
    elif length <= 0xFFFF:
        header.append(mask_bit | 126)
        header += struct.pack("!H", length)
    else:
        header.append(mask_bit | 127)
        header += struct.pack("!Q", length)
    if mask:
        key = mask_key or os.urandom(4)
        header += key
        data = bytes(b ^ key[i % 4] for i, b in enumerate(data))
    return bytes(header) + data


def read_frame(reader: SocketBuffer, max_payload: int = MAX_MESSAGE_BYTES,
               require_masked: bool = True):
    """Return (fin, opcode, payload). Raises ValueError on protocol abuse."""
    head = reader.read_exact(2)
    fin = bool(head[0] & 0x80)
    opcode = head[0] & 0x0F
    masked = bool(head[1] & 0x80)
    if require_masked and not masked:
        raise ValueError("client frames must be masked")
    length = head[1] & 0x7F
    if length == 126:
        length = struct.unpack("!H", reader.read_exact(2))[0]
    elif length == 127:
        length = struct.unpack("!Q", reader.read_exact(8))[0]
        if length >> 63:
            raise ValueError("frame length overflow")
    if length > max_payload:
        raise ValueError("frame too large")
    key = reader.read_exact(4) if masked else None
    payload = reader.read_exact(length) if length else b""
    if payload and key:
        payload = bytes(b ^ key[i % 4] for i, b in enumerate(payload))
    return fin, opcode, payload


def build(msg_type: str, payload: dict | None = None, request_id: str = "") -> dict:
    return {
        "type": msg_type,
        "request_id": str(request_id)[:64],
        "ts": int(time.time()),
        "payload": payload or {},
    }


def validate_envelope(obj) -> dict:
    """Validate a parsed JSON message; returns the envelope or raises ValueError."""
    if not isinstance(obj, dict):
        raise ValueError("message must be an object")
    msg_type = obj.get("type")
    if msg_type not in MESSAGE_TYPES:
        raise ValueError(f"unknown message type: {msg_type!r}")
    payload = obj.get("payload", {})
    if not isinstance(payload, dict):
        raise ValueError("payload must be an object")
    request_id = obj.get("request_id", "")
    if not isinstance(request_id, str) or len(request_id) > 64:
        raise ValueError("bad request_id")
    return {"type": msg_type, "request_id": request_id,
            "ts": obj.get("ts", 0), "payload": payload}
