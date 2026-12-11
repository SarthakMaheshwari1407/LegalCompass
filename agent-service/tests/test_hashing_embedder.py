"""The local hashing embedding used for benchmarks at scale."""

from __future__ import annotations

import dataclasses
import math

from app.clients import embeddings_client
from app.services.hashing_embedder import DIMENSIONS, hashing_embedding


def cosine(a, b):
    return sum(x * y for x, y in zip(a, b, strict=True))  # vectors are unit length


def test_vectors_are_unit_length_and_deterministic():
    v = hashing_embedding("Weekly paralegal camps in Haveri villages")

    assert len(v) == DIMENSIONS
    assert math.isclose(math.sqrt(sum(x * x for x in v)), 1.0)
    assert v == hashing_embedding("weekly PARALEGAL camps in haveri villages!")


def test_shared_words_mean_similar_vectors():
    base = hashing_embedding("widow pension stopped after aadhaar records were digitised")
    close = hashing_embedding("widow pension stopped after the records were digitised")
    far = hashing_embedding("brick kiln workers were not paid their wages")

    assert cosine(base, close) > 0.7 > 0.2 > cosine(base, far)


async def test_selected_with_embedding_provider_hashing(monkeypatch):
    monkeypatch.setattr(
        embeddings_client, "settings",
        dataclasses.replace(embeddings_client.settings, embedding_provider="hashing"),
    )

    assert await embeddings_client.embed_text("pension desk", "query") == hashing_embedding("pension desk")
