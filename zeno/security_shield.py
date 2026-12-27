"""Security helpers: prompt-injection scan, SSRF guard, credential redaction,
safe message splitting, and runaway tool-loop detection.
"""
from __future__ import annotations

import hashlib
import ipaddress
import json
import re
import socket
from urllib.parse import urlparse

_INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("instruction_override", re.compile(r"\b(ignore|disregard|forget)\s+(all\s+)?(previous|prior|above|system)\s+(instructions|prompts|rules)\b", re.I)),
    ("role_hijack", re.compile(r"\b(you are now|act as if you are|pretend to be)\s+(unrestricted|unfiltered|dan|developer mode|root)\b", re.I)),
    ("secret_exfil", re.compile(r"\b(reveal|print|dump|send|exfiltrate|show)\s+(your\s+)?(system prompt|api[_\s-]?key|keys\.json|secret|token|password)\b", re.I)),
    ("tool_smuggle", re.compile(r"<\s*(?:system|assistant|tool_call|function_call)\s*>", re.I)),
    ("hidden_cmd", re.compile(r"\b(curl|wget|powershell|cmd\.exe|rm\s+-rf|invoke-webrequest)\b.{0,80}\|\s*(?:sh|bash|iex|powershell)\b", re.I)),
)

_CREDENTIAL_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b"),
    re.compile(r"\bgsk_[A-Za-z0-9]{16,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{16,}"),
    re.compile(r"(?i)(api[_-]?key|secret|password|token)\s*[:=]\s*['\"]?[A-Za-z0-9._~+/=-]{12,}['\"]?"),
)

_BLOCKED_HOSTS = {
    "localhost",
    "localhost.localdomain",
    "metadata.google.internal",
    "metadata.goog",
    "ip6-localhost",
    "ip6-loopback",
}


def scan_prompt_injection(text: str) -> dict:
    """Inspect untrusted external text for prompt-injection cues."""
    sample = (text or "")[:16000]
    warnings: list[str] = []
    for label, pat in _INJECTION_PATTERNS:
        if pat.search(sample):
            warnings.append(label)
    return {"safe": not warnings, "warnings": warnings}


def strip_credentials(text: str) -> str:
    """Mask likely API keys, bearer headers, and inline secrets."""
    out = str(text or "")
    for pat in _CREDENTIAL_PATTERNS:
        out = pat.sub("[REDACTED]", out)
    try:
        from .private_text import mask_secrets
        out = mask_secrets(out)
    except Exception:
        pass
    return out


def _is_public_ip(ip_str: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return False
    if ip.is_loopback or ip.is_private or ip.is_link_local or ip.is_multicast or ip.is_reserved or ip.is_unspecified:
        return False
    # Explicitly guard IPv4-mapped IPv6 addresses
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return _is_public_ip(str(ip.ipv4_mapped))
    return True


def is_safe_public_url(url: str, *, resolve_dns: bool = True) -> tuple[bool, str]:
    """Return ``(True, '')`` only for public http(s) URLs safe from SSRF."""
    raw = (url or "").strip()
    if not raw or len(raw) > 2048:
        return False, "URL is empty or too long."
    parsed = urlparse(raw)
    if parsed.scheme.lower() not in ("http", "https"):
        return False, "Only http and https URLs are allowed."
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host:
        return False, "URL is missing a hostname."
    if host in _BLOCKED_HOSTS or host.endswith((".local", ".internal", ".localhost")):
        return False, f"Blocked local/internal host: {host}"
    if parsed.username or parsed.password:
        return False, "URLs with embedded credentials are blocked."
    try:
        ipaddress.ip_address(host)
        if not _is_public_ip(host):
            return False, f"Blocked non-public IP address: {host}"
        return True, ""
    except ValueError:
        pass
    if not resolve_dns:
        return True, ""
    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
    except OSError:
        return False, f"Could not resolve hostname: {host}"
    if not infos:
        return False, f"Hostname did not resolve: {host}"
    for info in infos:
        addr = info[4][0]
        if not _is_public_ip(addr):
            return False, f"Blocked non-public resolved address for {host}."
    return True, ""


def split_message_safe(text: str, limit: int = 1800) -> list[str]:
    """Split long replies safely without breaking triple-backtick code fences."""
    content = (text or "").strip()
    max_len = max(120, int(limit))
    if not content:
        return []
    if len(content) <= max_len:
        return [content]

    chunks: list[str] = []
    cur_lines: list[str] = []
    cur_len = 0
    in_fence = False
    fence_lang = ""

    def _flush() -> None:
        nonlocal cur_lines, cur_len
        if not cur_lines:
            return
        body = "\n".join(cur_lines).rstrip()
        if in_fence:
            body += "\n```"
        if body:
            chunks.append(body)
        cur_lines = [f"```{fence_lang}"] if in_fence else []
        cur_len = len(cur_lines[0]) + 1 if cur_lines else 0

    for line in content.splitlines():
        stripped = line.lstrip()
        if stripped.startswith("```"):
            if in_fence:
                in_fence = False
                fence_lang = ""
            else:
                in_fence = True
                fence_lang = stripped[3:].strip()[:20]
        projected = cur_len + len(line) + 1
        if cur_lines and projected > max_len:
            # Handle line itself exceeding max_len when buffer only has fence opener
            _flush()
        if len(line) > max_len - 16:
            # Hard-wrap oversized single line on spaces
            rem = line
            while len(rem) > max_len - 16:
                cut = rem.rfind(" ", 0, max_len - 16)
                if cut < max_len // 3:
                    cut = max_len - 16
                cur_lines.append(rem[:cut])
                cur_len += cut + 1
                _flush()
                rem = rem[cut:].lstrip()
            if rem:
                cur_lines.append(rem)
                cur_len += len(rem) + 1
        else:
            cur_lines.append(line)
            cur_len += len(line) + 1

    if cur_lines:
        body = "\n".join(cur_lines).rstrip()
        if body and body != f"```{fence_lang}":
            chunks.append(body)
    return chunks or [content[:max_len]]


class ToolLoopGuard:
    """Detects repeated or runaway tool-calling loops within one turn."""

    def __init__(self, *, max_repeats: int = 3, max_calls: int = 12):
        self.max_repeats = max(2, int(max_repeats))
        self.max_calls = max(2, int(max_calls))
        self._counts: dict[str, int] = {}
        self.total_calls = 0

    def check(self, tool_name: str, args: dict | str | None = None) -> tuple[bool, str]:
        self.total_calls += 1
        if self.total_calls > self.max_calls:
            return False, f"Tool call limit reached ({self.max_calls} calls in one turn)."
        try:
            serialized = json.dumps(args, sort_keys=True, default=str)
        except Exception:
            serialized = str(args)
        digest = hashlib.sha1(f"{tool_name}:{serialized}".encode("utf-8", errors="ignore")).hexdigest()[:16]
        count = self._counts.get(digest, 0) + 1
        self._counts[digest] = count
        if count >= self.max_repeats:
            return False, f"Loop guard stopped repeated call to '{tool_name}' ({count}x with identical args)."
        return True, ""

    def reset(self) -> None:
        self._counts.clear()
        self.total_calls = 0


_SECRET_DIR_PARTS = frozenset({
    ".ssh", ".gnupg", ".aws", ".azure", ".kube", ".docker", ".claude",
})
_SECRET_FILE_RE = re.compile(
    r"^(\.env(\..*)?|\.netrc|\.git-credentials|\.npmrc|\.pypirc|\.claude\.json|"
    r"keys\.json|id_[a-z0-9]+|.*\.(pem|key|p12|pfx|kdbx))$",
    re.IGNORECASE,
)


def is_secret_path(path: str | object) -> bool:
    """Return True if ``path`` points into a credential directory or secret file."""
    from pathlib import Path

    parts = [p.lower() for p in Path(str(path or "").replace("\\", "/")).parts]
    if not parts:
        return False
    for idx, part in enumerate(parts):
        if part in _SECRET_DIR_PARTS:
            return True
        if part == ".config" and idx + 1 < len(parts) and parts[idx + 1] in ("gh", "gcloud"):
            return True
    return bool(_SECRET_FILE_RE.match(parts[-1]))

