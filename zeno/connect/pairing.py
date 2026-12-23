"""Single-use pairing codes for Zeno Connect.

Same model as phone_companion.py (token_urlsafe code, short TTL, consumed on
success) plus an attempt budget: repeated wrong guesses burn the code instead
of leaving it guessable for the whole TTL window.
"""
from __future__ import annotations

import secrets
import threading
import time

PAIRING_TTL_S = 180
MAX_ATTEMPTS = 5


class PairingManager:
    def __init__(self, ttl_s: float = PAIRING_TTL_S, max_attempts: int = MAX_ATTEMPTS,
                 clock=time.monotonic):
        self.ttl_s = ttl_s
        self.max_attempts = max_attempts
        self.clock = clock
        self.lock = threading.Lock()
        self.code = ""
        self.expires_at = 0.0
        self.attempts = 0

    def begin(self) -> str:
        with self.lock:
            self.code = secrets.token_urlsafe(24)
            self.expires_at = self.clock() + self.ttl_s
            self.attempts = 0
            return self.code

    def redeem(self, candidate: str) -> bool:
        with self.lock:
            if not self.code:
                return False
            if self.clock() >= self.expires_at:
                self.code = ""
                return False
            if secrets.compare_digest(str(candidate or "").encode("utf-8"),
                                      self.code.encode("utf-8")):
                self.code = ""  # single-use
                return True
            self.attempts += 1
            if self.attempts >= self.max_attempts:
                self.code = ""  # burned: too many guesses
            return False

    def status(self) -> str:
        with self.lock:
            if not self.code:
                return ""
            return "waiting" if self.clock() < self.expires_at else "expired"
