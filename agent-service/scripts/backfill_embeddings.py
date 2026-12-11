"""One-off: embed every approved post that does not have a vector yet.

Run after seeding (the seed already does this), and again after a batch of
approvals, to enable vector Similar Cases. Without it, retrieval falls back
to Postgres full-text search, which still works.

    agent-service/.venv/Scripts/python agent-service/scripts/backfill_embeddings.py

Requires GEMINI_API_KEY. The model and size come from app.config (the single
place they are defined). The embedding text is built by
services.embeddings.build_embedding_source, the same function the live path
uses, so backfilled and freshly-embedded posts land in the same space.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import settings  # noqa: E402
from app.services.embeddings import backfill_missing_embeddings  # noqa: E402


async def main() -> int:
    if not settings.embeddings_enabled:
        print(
            "GEMINI_API_KEY is not set, so there is no embedding provider.\n"
            "Similar Cases will keep using the lexical fallback, which works.\n"
            "Set the key and re-run this to enable vector retrieval."
        )
        return 1

    embedded, failed = await backfill_missing_embeddings()
    print(f"\nDone. {embedded} embedded, {failed} failed.")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
