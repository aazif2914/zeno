"""Best-effort credential filtering at the provider boundary."""
from __future__ import annotations
import os
import re
from functools import lru_cache
from pathlib import Path

_SECRET = re.compile(
    r"""(?ix)
    \b(?:sk-(?:proj-)?[a-z0-9_-]{12,}|gh[pousr]_[a-z0-9_]{15,}|github_pat_[a-z0-9_]{15,}|
          xox[baprs]-[a-z0-9-]{12,}|AKIA[A-Z0-9]{16})\b
    |(?<=\bBearer\s)[a-z0-9._~+/=-]{12,}
    |\b(?:password|api[\s_-]*key|access[\s_-]*token|otp)\s*(?:[:=]|\bis\b)\s*["']?[^\s"';,]{4,}
    """
)
_SENSITIVE_ENV = re.compile(r"(?:^|_)(?:API_KEY|ACCESS_KEY|TOKEN|SECRET|PASSWORD|PASSCODE|APP_PASSWORD|PRIVATE_KEY)(?:_|$)", re.I)
_OTP = re.compile(r"(?i)\b(?:otp|one[- ]time (?:code|password)|(?:verification|security) code|2fa code)"
                  r"\s*(?:(?:is|equals)\s+|[:=]\s*)?\d{4,8}\b")
_TOOL_MARKUP = re.compile(r"(?is)<(?:tool_call|function_call)(?:\s[^>]{0,300})?>.*?(?:</(?:tool_call|function_call)\s*>|\Z)")


@lru_cache(maxsize=8)
def _exact_secret_pattern(values: tuple[str, ...]):
    return re.compile("|".join(re.escape(value) for value in values)) if values else None


def _env_secrets():
    # Short values have too many collisions with ordinary text. PIN/OTP command shapes
    # are handled separately by the credential-command and one-time-code filters.
    return tuple(sorted({value.strip() for key, value in os.environ.items()
                         if _SENSITIVE_ENV.search(key) and 8 <= len(value.strip()) <= 4096},
                        key=lambda value: (-len(value), value)))


@lru_cache(maxsize=24)
def _read_key_values(path: Path, modified: int, size: int, section: str) -> tuple[str, ...]:
    from .config import KEY_PROVIDERS, _read_json

    data = _read_json(path)
    values = data.get(section, {}) if section else data
    if not isinstance(values, dict):
        return ()
    if section == "media":
        values = {"worker_key": values.get("worker_key")}
    providers = {name for name, _ in KEY_PROVIDERS} | {"worker_key"}
    return tuple(value.strip() for name, value in values.items()
                 if (section or name in providers) and isinstance(value, str) and 8 <= len(value.strip()) <= 4096)


def _known_secrets() -> tuple[str, ...]:
    from .config import CONFIG_DIR

    values = set(_env_secrets())
    worker_secret = os.getenv("GPU_WORKER_KEY", "")
    if len(worker_secret) >= 8:
        values.add(worker_secret)
    for filename, section in (("keys.json", ""), ("speech_connections.json", "keys"), ("config.json", "media")):
        path = CONFIG_DIR / filename
        try:
            version = path.stat()
        except OSError:
            continue
        values.update(_read_key_values(path, version.st_mtime_ns, version.st_size, section))
    return tuple(sorted(values, key=lambda value: (-len(value), value)))


def hide_tool_markup(value: str) -> str:
    return _TOOL_MARKUP.sub("", value).strip()


_CARD = re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")


def _card(value: str) -> bool:
    digits = [int(n) for n in value if n.isdigit()]
    if not 13 <= len(digits) <= 19 or len(set(digits)) == 1:
        return False
    values = [n * (2 if i % 2 else 1) for i, n in enumerate(reversed(digits))]
    return sum(n - 9 if n > 9 else n for n in values) % 10 == 0


def mask_secrets(value: str) -> str:
    value = re.sub(r"(?i)ZP1\.[kcm]\.[a-z0-9-]+\.[a-z0-9_-]+", "[pairing code hidden]", value)
    value = re.sub(r"(?i)zeno-(?:gpu|media|colab)-[a-z0-9_-]+", "[credential hidden]", value)
    pattern = _exact_secret_pattern(_known_secrets())
    if pattern is not None:
        value = pattern.sub("[credential hidden]", value)
    value = _OTP.sub("[code hidden]", value)
    value = _SECRET.sub("[credential hidden]", value)
    return _CARD.sub(lambda match: "[card hidden]" if _card(match[0]) else match[0], value)
