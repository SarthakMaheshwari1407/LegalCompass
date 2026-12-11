"""POST /library-query — "Ask the library", streamed as NDJSON events.

One JSON object per line, so the browser can act on each as it arrives:

  {"type": "status", "message": "Searching the library…"}
  {"type": "claim", "text": "...", "citations": [{"post_id", "field", "title"}]}
  {"type": "helpline", "message": "..."}
  {"type": "error", "message": "..."}
  {"type": "done", "kind": "answer" | "no_answer" | "helpline", ...}

Claims are only sent after citation verification (see
services/library_answer.py), never as raw model tokens.
"""

from __future__ import annotations

import json
import logging

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse

from app.clients.ai_client import AIUnavailable
from app.clients.supabase_client import get_supabase_admin_client
from app.deps import verify_internal_key
from app.schemas.request_schemas import LibraryQueryRequest
from app.services.access import load_requester
from app.services.ai_guard import ai_guard
from app.services.embeddings import embed_query
from app.services.library_answer import answer_events
from app.services.library_cache import SupabaseAnswerCache
from app.services.library_search import SupabaseRetriever

logger = logging.getLogger(__name__)

router = APIRouter(tags=["agent"], dependencies=[Depends(verify_internal_key), Depends(ai_guard)])


@router.post("/library-query")
async def library_query(payload: LibraryQueryRequest) -> StreamingResponse:
    requester = await load_requester(payload.requester_id)
    client = get_supabase_admin_client()
    retriever = SupabaseRetriever(client)
    cache = SupabaseAnswerCache(client)

    async def events():
        try:
            async for event in answer_events(
                payload.question, requester, retriever, embed=embed_query, cache=cache
            ):
                yield json.dumps(event) + "\n"
        except AIUnavailable as exc:
            yield json.dumps({"type": "error", "message": str(exc)}) + "\n"
        except Exception:  # noqa: BLE001
            logger.exception("library query failed")
            # The response has already started with a 200; report it in-band.
            yield json.dumps({"type": "error", "message": "The answer could not be completed. Please try again."}) + "\n"

    return StreamingResponse(
        events(),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
