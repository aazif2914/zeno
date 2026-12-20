"""Schema-validated structured JSON output helper with 1-retry repair."""
from __future__ import annotations

import json
import re
from typing import Any, Callable

_FENCE_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)```", re.I)


def extract_json_block(text: str) -> Any:
    """Parse JSON from raw text, a fenced code block, or the outermost object/array."""
    raw = (text or "").strip()
    if not raw:
        raise ValueError("Empty response; expected JSON.")
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        pass
    match = _FENCE_RE.search(raw)
    if match:
        try:
            return json.loads(match.group(1).strip())
        except json.JSONDecodeError:
            pass
    for open_ch, close_ch in (("{", "}"), ("[", "]")):
        start = raw.find(open_ch)
        end = raw.rfind(close_ch)
        if start != -1 and end > start:
            try:
                return json.loads(raw[start : end + 1])
            except json.JSONDecodeError:
                continue
    raise ValueError("No valid JSON object or array found in response.")


def validate_schema(data: Any, required: dict[str, type | tuple[type, ...]]) -> list[str]:
    """Validate that ``data`` is a dict containing required keys of expected types."""
    if not isinstance(data, dict):
        return ["Expected a JSON object at top level."]
    errors: list[str] = []
    for key, expected in required.items():
        if key not in data:
            errors.append(f"Missing required key: '{key}'.")
            continue
        val = data[key]
        # Avoid treating bool as int when int is requested
        if expected is int and isinstance(val, bool):
            errors.append(f"Key '{key}' must be int, got bool.")
        elif not isinstance(val, expected):
            exp_name = expected.__name__ if isinstance(expected, type) else "/".join(t.__name__ for t in expected)
            errors.append(f"Key '{key}' must be {exp_name}, got {type(val).__name__}.")
    return errors


def call_structured(
    call_fn: Callable[[str], str],
    prompt: str,
    required: dict[str, type | tuple[type, ...]],
    *,
    max_retries: int = 1,
) -> dict:
    """Invoke ``call_fn`` and parse/validate JSON, retrying once with error hints."""
    last_error = "No attempt executed."
    current_prompt = prompt
    for attempt in range(max(0, int(max_retries)) + 1):
        raw = call_fn(current_prompt)
        try:
            parsed = extract_json_block(raw)
        except ValueError as exc:
            last_error = str(exc)
        else:
            errors = validate_schema(parsed, required)
            if not errors:
                return {"ok": True, "data": parsed, "attempts": attempt + 1}
            last_error = "; ".join(errors)
        keys_desc = ", ".join(
            f"{k}: {v.__name__ if isinstance(v, type) else '/'.join(t.__name__ for t in v)}"
            for k, v in required.items()
        )
        current_prompt = (
            f"{prompt}\n\n"
            f"Your previous reply failed validation ({last_error}). "
            f"Reply ONLY with valid JSON containing keys: {keys_desc}."
        )
    return {"ok": False, "error": last_error, "attempts": max(0, int(max_retries)) + 1}
