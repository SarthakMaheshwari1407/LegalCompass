"""Retrieval for "Ask the library": hybrid search fused with RRF.

Two independent searches over approved posts:
  * vector: the question's embedding against post embeddings (meaning);
  * lexical: Postgres full-text search (exact words, names, acronyms).
Each produces a ranked list of post ids. Reciprocal Rank Fusion merges
them: a post's score is the sum over lists of 1 / (k + rank). It needs no
score normalisation (cosine similarity and ts_rank aren't comparable), and
a post that ranks well in both lists rises to the top.

Then visibility: the database searches see every approved post, so each
candidate is checked with access.can_see_post (the same rules as RLS) and
dropped if this requester may not see it. Over-fetching first keeps the top
k full after filtering.

The kept posts are split into citable chunks, one per non-empty field, each
labelled post_id:field. The model can only cite those labels.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Protocol

from app.services.access import POST_COLUMNS, Requester, can_see_post

log = logging.getLogger(__name__)

CITABLE_FIELDS = (
    "title", "problem", "context", "approach", "evidence_outcome", "what_worked",
    "what_failed", "why_worked_or_failed", "conditions", "cautions",
    "would_do_differently", "key_takeaway",
)
RRF_K = 60  # the usual constant: dampens the gap between rank 1 and rank 2


class Retriever(Protocol):
    """The three database reads retrieval needs. Implemented over Supabase REST
    (the API service) and over a direct Postgres connection (eval and tests);
    both call the same SQL functions."""

    async def vector(self, embedding: list[float], limit: int) -> list[str]: ...
    async def lexical(self, query: str, limit: int) -> list[str]: ...
    async def posts(self, ids: list[str]) -> list[dict]: ...


@dataclass(frozen=True)
class Chunk:
    post_id: str
    field: str
    text: str
    title: str

    @property
    def label(self) -> str:
        return f"{self.post_id}:{self.field}"


@dataclass
class Retrieved:
    posts: list[dict] = field(default_factory=list)  # visible, best first
    chunks: list[Chunk] = field(default_factory=list)
    mode: str = "none"  # hybrid, vector, lexical or none

    def chunk(self, label: str) -> Chunk | None:
        return next((c for c in self.chunks if c.label == label), None)


def rrf(rankings: list[list[str]], k: int = RRF_K) -> list[str]:
    """Reciprocal Rank Fusion: ids ordered by sum of 1 / (k + rank)."""
    scores: dict[str, float] = {}
    for ranking in rankings:
        for rank, item in enumerate(ranking, start=1):
            scores[item] = scores.get(item, 0.0) + 1.0 / (k + rank)
    return sorted(scores, key=lambda item: (-scores[item], item))


def chunks_of(post: dict) -> list[Chunk]:
    return [
        Chunk(post_id=str(post["id"]), field=name, text=str(post[name]).strip(), title=post["title"])
        for name in CITABLE_FIELDS
        if post.get(name) and str(post[name]).strip()
    ]


Embedder = Callable[[str], Awaitable[list[float] | None]]


async def search_library(
    question: str,
    requester: Requester,
    retriever: Retriever,
    *,
    embed: Embedder,
    top_k: int = 5,
    fetch: int = 20,
) -> Retrieved:
    async def vector_ids() -> list[str]:
        try:
            embedding = await embed(question)
        except Exception:  # noqa: BLE001 - lexical still works without it
            log.warning("embedding the question failed; lexical only", exc_info=True)
            return []
        return await retriever.vector(embedding, fetch) if embedding else []

    by_meaning, by_words = await asyncio.gather(vector_ids(), retriever.lexical(question, fetch))
    ranked = rrf([ids for ids in (by_meaning, by_words) if ids])
    if not ranked:
        return Retrieved()

    rows = {str(row["id"]): row for row in await retriever.posts(ranked)}
    visible = [rows[i] for i in ranked if i in rows and can_see_post(rows[i], requester)][:top_k]
    mode = "hybrid" if by_meaning and by_words else ("vector" if by_meaning else "lexical")
    return Retrieved(
        posts=visible,
        chunks=[chunk for post in visible for chunk in chunks_of(post)],
        mode=mode,
    )


# ---------------------------------------------------------------------------
# Retriever implementations
# ---------------------------------------------------------------------------


class SupabaseRetriever:
    """Used by the API service (service-role REST client)."""

    def __init__(self, client):
        self.client = client

    async def vector(self, embedding: list[float], limit: int) -> list[str]:
        def call():
            return self.client.rpc(
                "match_posts", {"query_embedding": embedding, "match_count": limit, "filter_sector": None}
            ).execute()

        rows = (await asyncio.to_thread(call)).data or []
        return [str(row["id"]) for row in rows]

    async def lexical(self, query: str, limit: int) -> list[str]:
        def call():
            return self.client.rpc(
                "search_posts_lexical", {"query_text": query, "match_count": limit, "filter_sector": None}
            ).execute()

        rows = (await asyncio.to_thread(call)).data or []
        return [str(row["id"]) for row in rows]

    async def posts(self, ids: list[str]) -> list[dict]:
        def call():
            return self.client.table("posts").select(POST_COLUMNS).in_("id", ids).execute()

        return (await asyncio.to_thread(call)).data or []


class PostgresRetriever:
    """Used by the eval script and tests: a direct psycopg pool, same SQL."""

    def __init__(self, pool):
        self.pool = pool

    async def vector(self, embedding: list[float], limit: int) -> list[str]:
        literal = "[" + ",".join(repr(float(v)) for v in embedding) + "]"
        async with self.pool.connection() as conn:
            cursor = await conn.execute(
                "select id from match_posts(%s::vector, %s, null)", [literal, limit]
            )
            return [str(row["id"]) for row in await cursor.fetchall()]

    async def lexical(self, query: str, limit: int) -> list[str]:
        async with self.pool.connection() as conn:
            cursor = await conn.execute("select id from search_posts_lexical(%s, %s, null)", [query, limit])
            return [str(row["id"]) for row in await cursor.fetchall()]

    async def posts(self, ids: list[str]) -> list[dict]:
        async with self.pool.connection() as conn:
            cursor = await conn.execute(
                f"select {POST_COLUMNS} from posts where id = any(%s::uuid[])", [ids]
            )
            return await cursor.fetchall()
