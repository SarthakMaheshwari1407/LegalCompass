"""Embedding helpers for posts and queries.

Every post vector — live, backfilled or seeded — is built by
build_embedding_source + embed_text from this package, so seeded and freshly
submitted posts land in the same vector space.
"""

from __future__ import annotations

from fastapi.concurrency import run_in_threadpool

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


async def embed_post(post_id: str) -> bool:
    """Compute and store one post's embedding. Returns False when disabled.

    Writing `embedding` on an approved post does not unpublish it: the
    moderation trigger exempts the service role. See the note on
    reset_status_on_org_edit in supabase/schema.sql.
    """
    if not settings.embeddings_enabled:
        return False

    client = get_supabase_admin_client()

    def _fetch():
        return (
            client.table("posts")
            .select("id, title, problem, key_takeaway")
            .eq("id", post_id)
            .maybe_single()
            .execute()
        )

    result = await run_in_threadpool(_fetch)
    post = getattr(result, "data", None)
    if not post:
        return False

    vector = await embed_text(build_embedding_source(post), "document")

    def _update():
        return client.table("posts").update({"embedding": vector}).eq("id", post_id).execute()

    await run_in_threadpool(_update)
    return True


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
