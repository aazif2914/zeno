"""Per-model context window budgeting and deterministic conversation compaction."""
from __future__ import annotations

MODEL_CONTEXT_WINDOWS: dict[str, int] = {
    "gemini-2.5-pro": 1_000_000,
    "gemini-2.5-flash": 1_000_000,
    "gemini-2.0-flash": 1_000_000,
    "gemini-1.5": 1_000_000,
    "claude-3": 200_000,
    "claude-sonnet": 200_000,
    "claude-opus": 200_000,
    "gpt-4o": 128_000,
    "gpt-4.1": 128_000,
    "gpt-5": 200_000,
    "deepseek": 64_000,
    "qwen": 32_000,
    "llama-3.3": 128_000,
    "llama-3.1": 64_000,
    "llama": 32_000,
    "mistral": 32_000,
    "nemotron": 32_000,
    "gemma": 16_000,
    "ollama": 8_192,
    "opencode": 32_000,
}

DEFAULT_CONTEXT_WINDOW = 16_000


def context_window_for(model_name: str = "") -> int:
    low = (model_name or "").strip().lower()
    if not low:
        return DEFAULT_CONTEXT_WINDOW
    for key, window in MODEL_CONTEXT_WINDOWS.items():
        if key in low:
            return window
    return DEFAULT_CONTEXT_WINDOW


def estimate_tokens(text: str) -> int:
    return max(1, (len(str(text or "")) + 3) // 4) if text else 0


def history_tokens(history: list[dict]) -> int:
    return sum(estimate_tokens(str(m.get("content") or "")) + 4 for m in (history or []))


def compact_history(
    history: list[dict],
    *,
    model: str = "",
    max_tokens: int | None = None,
    keep_recent: int = 8,
    summary_chars: int = 1600,
) -> tuple[list[dict], bool]:
    """Deterministically compact older turns once history exceeds the budget.

    Keeps the newest ``keep_recent`` messages verbatim and condenses older
    turns into a single compact summary record so long conversations never
    overflow the context window. Returns ``(new_history, was_compacted)``.
    """
    items = list(history or [])
    if not items:
        return [], False
    budget = int(max_tokens) if max_tokens is not None else min(12_000, max(2_000, context_window_for(model) // 4))
    if history_tokens(items) <= budget or len(items) <= max(2, keep_recent):
        return items, False

    tail = items[-max(2, int(keep_recent)) :]
    older = items[: -max(2, int(keep_recent))]
    snippets: list[str] = []
    for msg in older:
        role = str(msg.get("role") or "user").lower()
        tag = "User" if role == "user" else "Zeno"
        text = " ".join(str(msg.get("content") or "").split())
        if not text:
            continue
        snippets.append(f"{tag}: {text[:140]}")
    joined = " | ".join(snippets)
    if len(joined) > summary_chars:
        # Keep the start (topic anchor) and end (most recent context) of older turns
        half = max(200, (summary_chars - 24) // 2)
        joined = f"{joined[:half]} ... {joined[-half:]}"
    summary_msg = {
        "role": "assistant",
        "content": f"[Earlier conversation summary ({len(older)} messages): {joined}]",
    }
    return [summary_msg, *tail], True
