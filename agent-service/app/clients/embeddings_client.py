"""Embedding provider: Gemini.

Uses the same Gemini key as generation, with the model and output size from
app.config (the single place they are defined). Gemini embedding models can
shorten their output, and we ask for exactly `settings.embedding_dimensions`
values so the vectors fit the posts.embedding vector(1536) column.

Posts and search queries are embedded with different task types
(RETRIEVAL_DOCUMENT vs RETRIEVAL_QUERY): the model is trained to place a
question near the documents that answer it, which works better than
embedding both the same way.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal

from app.config import settings

EmbeddingTask = Literal["document", "query"]

_TASK_TYPES: dict[EmbeddingTask, str] = {
    "document": "RETRIEVAL_DOCUMENT",
    "query": "RETRIEVAL_QUERY",
}

# The embedding model reads at most ~2k tokens; ~8k characters stays inside it.
MAX_INPUT_CHARS = 8_000


@lru_cache(maxsize=1)
def get_embeddings_client():
    if not settings.gemini_api_key:
        raise RuntimeError(
            "GEMINI_API_KEY is not configured; embeddings are unavailable. "
            "Callers should check settings.embeddings_enabled first."
        )

    from google import genai

    return genai.Client(api_key=settings.gemini_api_key)


async def embed_text(text: str, task: EmbeddingTask) -> list[float]:
    if settings.embedding_provider == "hashing":
        from app.services.hashing_embedder import hashing_embedding

        return hashing_embedding(text, settings.embedding_dimensions)

    from google.genai import types

    client = get_embeddings_client()
    response = await client.aio.models.embed_content(
        model=settings.embedding_model,
        contents=text.replace("\n", " ")[:MAX_INPUT_CHARS],
        config=types.EmbedContentConfig(
            task_type=_TASK_TYPES[task],
            output_dimensionality=settings.embedding_dimensions,
        ),
    )
    values = response.embeddings[0].values
    if len(values) != settings.embedding_dimensions:
        raise ValueError(
            f"Expected {settings.embedding_dimensions} dimensions from "
            f"{settings.embedding_model}, got {len(values)}."
        )
    return list(values)
