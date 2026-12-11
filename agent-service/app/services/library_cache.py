"""Semantic cache for "Ask the library".

Answering costs two model calls (draft + verification). Many questions are
asked again in other words ("how did widows get pensions back?" / "how were
stopped widow pensions restored?"). If a new question's embedding is close
enough (cosine similarity >= LIBRARY_CACHE_SIMILARITY) to one already
answered, the verified answer is reused.

Two safety rules:
  * Scope: answers are shared only between askers who see the same library
    (anonymous, registered, verified organisation, admin). And on every hit
    each cited post is checked again with can_see_post for the new asker;
    if any fails, it's a miss.
  * Freshness: a trigger deletes every cached answer that cites a post when
    that post's content or visibility changes.

Only real answers are cached. "No answer" isn't: a post published tomorrow
might answer it.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

from psycopg.types.json import Jsonb

from app.services.access import Requester


def scope_for(requester: Requester) -> str:
    if requester.is_admin:
        return "admin"
    if requester.verified_org:
        return "verified_org"
    return "registered" if requester.id else "anon"


@dataclass(frozen=True)
class CachedAnswer:
    id: int
    answer: dict
    cited_post_ids: list[str]
    similarity: float


class AnswerCache(Protocol):
    async def lookup(self, scope: str, embedding: list[float], min_similarity: float) -> CachedAnswer | None: ...
    async def store(self, scope: str, question: str, embedding: list[float], answer: dict,
                    cited_post_ids: list[str]) -> None: ...
    async def mark_hit(self, cache_id: int) -> None: ...


def _literal(embedding: list[float]) -> str:
    return "[" + ",".join(repr(float(v)) for v in embedding) + "]"


def _cached(row: dict | None) -> CachedAnswer | None:
    if not row:
        return None
    return CachedAnswer(int(row["id"]), row["answer"], [str(i) for i in row["cited_post_ids"]],
                        float(row["similarity"]))


class SupabaseAnswerCache:
    """Used by the API service."""

    def __init__(self, client):
        self.client = client

    async def lookup(self, scope, embedding, min_similarity):
        result = await asyncio.to_thread(lambda: self.client.rpc("match_library_cache", {
            "p_scope": scope, "p_embedding": embedding, "p_min_similarity": min_similarity,
        }).execute())
        rows = result.data or []
        return _cached(rows[0] if rows else None)

    async def store(self, scope, question, embedding, answer, cited_post_ids):
        await asyncio.to_thread(lambda: self.client.table("library_answer_cache").insert({
            "scope": scope, "question": question, "embedding": embedding,
            "answer": answer, "cited_post_ids": cited_post_ids,
        }).execute())

    async def mark_hit(self, cache_id):
        # Read-modify-write is fine here: hit_count is a statistic, not a limit.
        def bump():
            row = self.client.table("library_answer_cache").select("hit_count").eq("id", cache_id).single().execute()
            return self.client.table("library_answer_cache").update({
                "hit_count": (row.data or {}).get("hit_count", 0) + 1,
                "last_hit_at": datetime.now(UTC).isoformat(),
            }).eq("id", cache_id).execute()

        await asyncio.to_thread(bump)


class PostgresAnswerCache:
    """Used by tests and the cache benchmark."""

    def __init__(self, pool):
        self.pool = pool

    async def lookup(self, scope, embedding, min_similarity):
        async with self.pool.connection() as conn:
            cursor = await conn.execute(
                "select * from match_library_cache(%s, %s::vector, %s)",
                [scope, _literal(embedding), min_similarity],
            )
            return _cached(await cursor.fetchone())

    async def store(self, scope, question, embedding, answer, cited_post_ids):
        async with self.pool.connection() as conn:
            await conn.execute(
                """insert into library_answer_cache (scope, question, embedding, answer, cited_post_ids)
                   values (%s, %s, %s::vector, %s, %s::uuid[])""",
                [scope, question, _literal(embedding), Jsonb(answer), cited_post_ids],
            )

    async def mark_hit(self, cache_id):
        async with self.pool.connection() as conn:
            await conn.execute(
                "update library_answer_cache set hit_count = hit_count + 1, last_hit_at = now() where id = %s",
                [cache_id],
            )
