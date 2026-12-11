"""Which retrieval path does similar-cases take?

No database and no real embedding provider: the Supabase client and the
embedding call are replaced with fakes, so these tests run anywhere and
never spend API credit.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.services import embeddings, similarity

FAKE_VECTOR = [0.1] * 1536


class FakeSupabase:
    """Records RPC calls and answers them from a canned table."""

    def __init__(self, rpc_rows: dict[str, list[dict]]):
        self.rpc_rows = rpc_rows
        self.rpc_calls: list[str] = []

    def rpc(self, name: str, params: dict):
        self.rpc_calls.append(name)
        rows = self.rpc_rows.get(name, [])
        return SimpleNamespace(execute=lambda: SimpleNamespace(data=rows))


@pytest.fixture
def fake_db(monkeypatch):
    def install(rpc_rows: dict[str, list[dict]]) -> FakeSupabase:
        db = FakeSupabase(rpc_rows)
        monkeypatch.setattr(similarity, "get_supabase_admin_client", lambda: db)
        return db

    return install


async def test_vector_path_used_when_embeddings_exist(fake_db, monkeypatch):
    async def fake_embed_query(query: str):
        return FAKE_VECTOR

    monkeypatch.setattr(embeddings, "embed_query", fake_embed_query)
    db = fake_db({"match_posts": [{"id": "p1", "title": "T", "similarity": 0.9}]})

    rows, mode = await similarity._retrieve_candidates("cybercrime training", 5, None)

    assert mode == "vector"
    assert rows[0]["id"] == "p1"
    assert db.rpc_calls == ["match_posts"]


async def test_lexical_fallback_when_embedding_call_fails(fake_db, monkeypatch):
    async def failing_embed_query(query: str):
        raise RuntimeError("embedding provider is down")

    monkeypatch.setattr(embeddings, "embed_query", failing_embed_query)
    db = fake_db({"search_posts_lexical": [{"id": "p2", "title": "T", "similarity": 0.3}]})

    rows, mode = await similarity._retrieve_candidates("cybercrime training", 5, None)

    assert mode == "lexical"
    assert rows[0]["id"] == "p2"
    # The vector search is never attempted without a query vector.
    assert db.rpc_calls == ["search_posts_lexical"]


async def test_lexical_fallback_when_no_post_has_a_vector(fake_db, monkeypatch):
    async def fake_embed_query(query: str):
        return FAKE_VECTOR

    monkeypatch.setattr(embeddings, "embed_query", fake_embed_query)
    db = fake_db({
        "match_posts": [],  # no stored embeddings yet
        "search_posts_lexical": [{"id": "p3", "title": "T", "similarity": 0.2}],
    })

    rows, mode = await similarity._retrieve_candidates("cybercrime training", 5, None)

    assert mode == "lexical"
    assert db.rpc_calls == ["match_posts", "search_posts_lexical"]
