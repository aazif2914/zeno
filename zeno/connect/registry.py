"""Paired-device registry for Zeno Connect.

Mirrors phone_companion.py's storage discipline: only SHA-256 digests of
device tokens are persisted, writes are atomic (temp file + replace), and
records are strictly validated on load. Adds grant tiers and token expiry,
which the older HTTP companion did not have.
"""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import threading
import time
from pathlib import Path
from tempfile import NamedTemporaryFile

TIERS = ("chat", "control", "dangerous")
MAX_DEVICES = 16


class DeviceRegistry:
    def __init__(self, path: Path | None = None):
        self.path = path
        self.lock = threading.RLock()
        self.records = self._load()

    @staticmethod
    def digest(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    def _load(self) -> dict:
        if self.path is None:
            return {}
        try:
            with self.path.open(encoding="utf-8") as fh:
                raw = json.loads(fh.read(65536))
        except (OSError, ValueError):
            return {}
        if not isinstance(raw, dict):
            return {}
        records = {}
        for digest, rec in list(raw.items())[:MAX_DEVICES]:
            if not (isinstance(rec, dict) and re.fullmatch(r"[a-f0-9]{64}", str(digest))):
                continue
            if not (isinstance(rec.get("id"), str) and re.fullmatch(r"[a-f0-9]{16}", rec["id"])):
                continue
            if not isinstance(rec.get("name"), str):
                continue
            tier = rec.get("tier") if rec.get("tier") in TIERS else "chat"
            try:
                thread_id = int(rec.get("thread_id") or 0)
            except (TypeError, ValueError):
                thread_id = 0
            records[digest] = {
                "id": rec["id"],
                "name": rec["name"][:48],
                "tier": tier,
                "created": float(rec.get("created") or 0),
                "last_seen": float(rec.get("last_seen") or 0),
                "expires_at": float(rec.get("expires_at") or 0),
                "thread_id": max(0, thread_id),
            }
        return records

    def _save(self) -> None:
        if self.path is None:
            return
        folder = self.path.parent
        folder.mkdir(parents=True, exist_ok=True)
        tmp = NamedTemporaryFile("w", encoding="utf-8", dir=folder, delete=False)
        staged = Path(tmp.name)
        try:
            with tmp:
                json.dump(self.records, tmp)
            staged.replace(self.path)
        finally:
            staged.unlink(missing_ok=True)

    def _purge_expired(self, now: float) -> bool:
        dead = [d for d, r in self.records.items()
                if r["expires_at"] and now >= r["expires_at"]]
        for d in dead:
            del self.records[d]
        return bool(dead)

    def add(self, name: str, tier: str = "chat", ttl_s: float | None = None):
        """Create a device. Returns (record, plaintext_token). Token is shown once."""
        if tier not in TIERS:
            raise ValueError(f"unknown tier: {tier}")
        now = time.time()
        with self.lock:
            if self._purge_expired(now):
                self._save()
            if len(self.records) >= MAX_DEVICES:
                raise ValueError("Forget a device on the PC before adding another.")
            token = secrets.token_urlsafe(32)
            record = {
                "id": secrets.token_hex(8),
                "name": (name or "").strip()[:48] or "Phone",
                "tier": tier,
                "created": now,
                "last_seen": now,
                "expires_at": (now + ttl_s) if ttl_s else 0.0,
                "thread_id": 0,
            }
            self.records[self.digest(token)] = record
            self._save()
            return dict(record), token

    def authenticate(self, token: str) -> dict | None:
        if not token:
            return None
        now = time.time()
        with self.lock:
            record = self.records.get(self.digest(token))
            if record is None:
                return None
            if record["expires_at"] and now >= record["expires_at"]:
                del self.records[self.digest(token)]
                self._save()
                return None
            record["last_seen"] = now
            self._save()
            return dict(record)

    def get(self, device_id: str) -> dict | None:
        with self.lock:
            for record in self.records.values():
                if record["id"] == device_id:
                    return dict(record)
            return None

    def list_devices(self) -> list[dict]:
        with self.lock:
            if self._purge_expired(time.time()):
                self._save()
            return [dict(r) for r in sorted(self.records.values(), key=lambda r: r["created"])]

    def forget(self, device_id: str) -> bool:
        with self.lock:
            kept = {d: r for d, r in self.records.items() if r["id"] != device_id}
            if kept == self.records:
                return False
            self.records = kept
            self._save()
            return True

    def set_tier(self, device_id: str, tier: str) -> bool:
        if tier not in TIERS:
            raise ValueError(f"unknown tier: {tier}")
        with self.lock:
            for record in self.records.values():
                if record["id"] == device_id:
                    record["tier"] = tier
                    self._save()
                    return True
            return False

    def set_thread_id(self, device_id: str, thread_id: int) -> bool:
        """Bind a device to its persistent conversation thread (0 = unbound)."""
        if isinstance(thread_id, bool) or not isinstance(thread_id, int) or thread_id < 0:
            raise ValueError("thread_id must be a non-negative int")
        with self.lock:
            for record in self.records.values():
                if record["id"] == device_id:
                    record["thread_id"] = thread_id
                    self._save()
                    return True
            return False

    def __len__(self) -> int:
        with self.lock:
            return len(self.records)
