"""Embedding helpers for posts and queries.

Every post vector — from the worker's embed_post stage, the backfill script
or the seed — is built by build_embedding_source + embed_text, so seeded and
freshly approved posts land in the same vector space.
"""

from __future__ import annotations

from app.clients.embeddings_client import embed_text
from app.clients.supabase_client import get_supabase_admin_client
from app.config import settings


def build_embedding_source(post: dict) -> str:
    """The canonical text an insight is embedded from.

    Title, problem and key takeaway: what a post is about, without the long
    narrative fields that would dilute the vector.
    """
    return f"{post.get('title', '')}. {post.get('problem', '')} {post.get('key_takeaway', '')}".strip()


async def embed_query(query: str) -> list[float] | None:
    """Embed a search query, or None when no provider is configured."""
    if not settings.embeddings_enabled:
        return None
    return await embed_text(query, "query")


async def backfill_missing_embeddings(log=print) -> tuple[int, int]:
    """Embed every approved post that has no vector yet.

    Used by scripts/backfill_embeddings.py and supabase/seed.py, so all three
    entry points (live, backfill, seed) share one model and one text recipe.
    Returns (embedded, failed).
    """
    client = get_supabase_admin_client()
    result = (
        client.table("posts")
        .select("id, title, problem, key_takeaway")
        .eq("status", "approved")
        .is_("embedding", "null")
        .execute()
    )
    posts = result.data or []
    if not posts:
        log("Every approved post already has an embedding. Nothing to do.")
        return 0, 0

    log(f"Embedding {len(posts)} post(s) with {settings.embedding_model} ({settings.embedding_dimensions} dims)…")
    failures = 0
    for post in posts:
        try:
            vector = await embed_text(build_embedding_source(post), "document")
            # Writing embedding on an approved post does not unpublish it: the
            # moderation trigger exempts the service role.
            client.table("posts").update({"embedding": vector}).eq("id", post["id"]).execute()
            log(f"  ok   {post['title'][:70]}")
        except Exception as exc:  # noqa: BLE001 — report and continue with the rest
            failures += 1
            log(f"  FAIL {post['title'][:70]} — {exc}")
    return len(posts) - failures, failures
