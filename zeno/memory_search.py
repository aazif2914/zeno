"""Optional local embeddings and deterministic rank fusion for Second Brain."""
from __future__ import annotations

import math
import struct

import requests

from .private_text import mask_secrets

EMBEDDING_MODEL = "all-minilm"
INDEX_LIMIT = 10_000
BATCH_SIZE = 16


def local_embeddings(texts: list[str], *, timeout: float = 12) -> list[tuple[float, ...]]:
    from .providers.ollama import URL

    if not texts:
        return []
    with requests.Session() as session:
        session.trust_env = False
        response = session.post(
            URL + "/api/embed", timeout=timeout, allow_redirects=False,
            json={"model": EMBEDDING_MODEL, "input": [mask_secrets(text)[:3600] for text in texts],
                  "truncate": True},
        )
        response.raise_for_status()
        result = response.json().get("embeddings", [])
    if len(result) != len(texts):
        raise ValueError("Ollama returned an incomplete embedding batch.")
    return [_normal_vector(vector) for vector in result]


def _normal_vector(vector) -> tuple[float, ...]:
    if not isinstance(vector, list) or not 1 <= len(vector) <= 1024:
        raise ValueError("Embedding dimension is unavailable.")
    values = tuple(float(value) for value in vector)
    length = math.sqrt(sum(value * value for value in values))
    if not math.isfinite(length) or not length:
        raise ValueError("Embedding is empty or invalid.")
    return tuple(value / length for value in values)


def pack(vector: tuple[float, ...]) -> bytes:
    return struct.pack(f"<{len(vector)}f", *vector)


def cosine(query: tuple[float, ...], stored: bytes) -> float:
    if len(stored) != 4 * len(query):
        return 0.0
    values = struct.unpack(f"<{len(query)}f", stored)
    return sum(a * b for a, b in zip(query, values))


def fuse_rankings(*rankings: list[int]) -> list[int]:
    """Reciprocal rank fusion with stable ordering for equally ranked notes."""
    scores = {}
    for ranked in rankings:
        for index, note_id in enumerate(dict.fromkeys(ranked), start=1):
            scores[note_id] = scores.get(note_id, 0) + 1 / (60 + index)
    return sorted(scores, key=lambda note_id: -scores[note_id])

