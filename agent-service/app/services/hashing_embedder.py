"""A local, free, deterministic embedding: feature hashing.

Used for benchmarks at scale (100,000 synthetic insights) and load tests,
where calling a paid embedding API 100,000 times would be slow, costly and
pointless. Select it with EMBEDDING_PROVIDER=hashing.

How it works: lower-case the text, take its words and adjacent word pairs,
hash each one (BLAKE2b) to a position among the 1536 dimensions and a sign
(+1/-1), add them up, and scale the vector to length 1. Texts sharing many
words end up pointing in similar directions, so nearest-neighbour search
behaves like it does on real data: there are clusters, and near and far
neighbours.

What it is NOT: semantic. "pension stopped" and "allowance halted" share no
words, so they look unrelated. Index speed, size and recall against exact
search are valid on these vectors; retrieval QUALITY must be measured with
the real model (docs/RAG_EVAL.md).
"""

from __future__ import annotations

import hashlib
import math
import re

DIMENSIONS = 1536
_WORD = re.compile(r"[a-z0-9]+")


def _slot(feature: str) -> tuple[int, float]:
    digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
    value = int.from_bytes(digest, "little")
    return value % DIMENSIONS, (1.0 if (value >> 63) & 1 else -1.0)


def hashing_embedding(text: str, dimensions: int = DIMENSIONS) -> list[float]:
    words = _WORD.findall(text.lower())
    features = words + [f"{a} {b}" for a, b in zip(words, words[1:], strict=False)]
    vector = [0.0] * dimensions
    for feature in features:
        index, sign = _slot(feature)
        vector[index % dimensions] += sign
    norm = math.sqrt(sum(v * v for v in vector)) or 1.0
    return [v / norm for v in vector]
