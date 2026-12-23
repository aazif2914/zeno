"""Learned rules: durable user-taught behavioral rules for the persona.

Stored as one JSON file beside the other user config. Rules are explicit
(user: `learn rule ...` in chat) in this phase — no silent self-training.
The persona prompt appends enabled rules (see persona.load_system_prompt),
and match() ranks rules by keyword overlap for targeted surfaces.
"""
from __future__ import annotations

import json
import re
import secrets
import threading
import time
from pathlib import Path
from tempfile import NamedTemporaryFile

MAX_RULES = 100
MAX_RULE_CHARS = 300
_TOKEN = re.compile(r"[a-z0-9][a-z0-9_-]{1,30}")


def _tokens(text: str) -> set[str]:
    return set(_TOKEN.findall(text.lower())) - {
        "the", "and", "for", "that", "this", "with", "you", "are", "should"}


def _norm(text: str) -> str:
    return " ".join(str(text or "").lower().split())


class LearnedRulesStore:
    def __init__(self, path: Path | None = None):
        self.path = path
        self.lock = threading.RLock()
        self.rules = self._load()

    def _load(self) -> list[dict]:
        if self.path is None:
            return []
        try:
            with self.path.open(encoding="utf-8") as fh:
                raw = json.loads(fh.read(262144))
        except (OSError, ValueError):
            return []
        if not isinstance(raw, list):
            return []
        rules = []
        for rec in raw[:MAX_RULES]:
            if isinstance(rec, dict) and isinstance(rec.get("text"), str) and rec["text"].strip():
                rules.append({
                    "id": str(rec.get("id") or secrets.token_hex(4))[:16],
                    "text": rec["text"].strip()[:MAX_RULE_CHARS],
                    "source": str(rec.get("source") or "user")[:32],
                    "hits": int(rec.get("hits") or 0) if str(rec.get("hits") or "").lstrip("-").isdigit() else 0,
                    "enabled": bool(rec.get("enabled", True)),
                    "created_at": float(rec["created_at"]) if str(rec.get("created_at") or "").replace(".", "", 1).isdigit() else 0.0,
                })
        return rules

    def _save(self) -> None:
        if self.path is None:
            return
        folder = self.path.parent
        folder.mkdir(parents=True, exist_ok=True)
        tmp = NamedTemporaryFile("w", encoding="utf-8", dir=folder, delete=False)
        staged = Path(tmp.name)
        try:
            with tmp:
                json.dump(self.rules, tmp)
            staged.replace(self.path)
        finally:
            staged.unlink(missing_ok=True)

    def add(self, text: str, source: str = "user") -> dict:
        clean = " ".join(str(text or "").split())[:MAX_RULE_CHARS]
        if not clean:
            raise ValueError("rule text is required")
        with self.lock:
            for rule in self.rules:
                if _norm(rule["text"]) == _norm(clean):
                    return dict(rule)  # idempotent on duplicate teaching
            if len(self.rules) >= MAX_RULES:
                raise ValueError("rule store is full; forget a rule first")
            rule = {"id": secrets.token_hex(4), "text": clean,
                    "source": str(source)[:32], "hits": 0, "enabled": True,
                    "created_at": time.time()}
            self.rules.append(rule)
            self._save()
            return dict(rule)

    def list(self, *, enabled_only: bool = False) -> list[dict]:
        with self.lock:
            return [dict(r) for r in self.rules if not enabled_only or r["enabled"]]

    def forget(self, target: str) -> bool:
        """Remove by id (digits/hex token) or by exact rule text."""
        needle = str(target or "").strip()
        with self.lock:
            kept = [r for r in self.rules
                    if not (r["id"] == needle or _norm(r["text"]) == _norm(needle))]
            if len(kept) == len(self.rules):
                return False
            self.rules = kept
            self._save()
            return True

    def match(self, text: str, limit: int = 5) -> list[dict]:
        """Enabled rules ranked by keyword overlap with the given text."""
        query = _tokens(text)
        if not query:
            return []
        scored = []
        with self.lock:
            for rule in self.rules:
                if not rule["enabled"]:
                    continue
                overlap = query & _tokens(rule["text"])
                if overlap:
                    scored.append((len(overlap), dict(rule)))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [rule for _score, rule in scored[:limit]]

    def prompt_block(self, rules=None) -> str:
        items = self.list(enabled_only=True) if rules is None else rules
        if not items:
            return ""
        lines = [f"- {r['text']}" for r in items[:20]]
        return ("\n\nLearned rules from the user (follow these; they take "
                "precedence over defaults when relevant):\n" + "\n".join(lines))[:2400]


_RULE_PREFIXES = (
    (re.compile(r"^always\s+(.+)$", re.IGNORECASE), "Always"),
    (re.compile(r"^never\s+(.+)$", re.IGNORECASE), "Never"),
    (re.compile(r"^from now on,?\s+(.+)$", re.IGNORECASE), "From now on"),
    (re.compile(r"^remember(?:\s+that|\s+to)?\s+(.+)$", re.IGNORECASE), None),
    (re.compile(r"^stop\s+(.+)$", re.IGNORECASE), "Stop"),
)


def detect_rule_phrase(text: str) -> str | None:
    """Recognize an explicit correction/instruction as a learnable rule.

    Anchored imperatives only ("Always ...", "Never ...", "From now on ...",
    "Remember ...", "Stop ...") with a substantive remainder, so ordinary
    chat is not silently turned into standing rules.
    """
    cleaned = " ".join(str(text or "").split()).rstrip(".!?").strip()
    if not cleaned or len(cleaned) > MAX_RULE_CHARS + 24:
        return None
    for pattern, label in _RULE_PREFIXES:
        match = pattern.match(cleaned)
        if not match:
            continue
        rest = match.group(1).strip()
        if not (12 <= len(rest) <= MAX_RULE_CHARS):
            return None
        if label is None:
            return rest[0].upper() + rest[1:]
        return f"{label} {rest}"
    return None
