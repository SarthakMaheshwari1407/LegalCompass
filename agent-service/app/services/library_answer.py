"""Answer a question from the whole library, with verified citations.

    question
      → guardrail: someone describing their own urgent legal problem is
        pointed to legal aid, not to the library
      → retrieve: hybrid search + RRF, only posts this requester may see
      → draft: the model writes claims, each citing post_id:field labels
      → verify, per claim:
          1. structural: every citation must be a label we actually showed
             (so it exists and is visible to this requester); bad ones are
             removed, and a claim left with none is dropped;
          2. support: a second, cheap model call checks each remaining claim
             against the exact text it cites; unsupported claims are dropped
      → nothing left? "I couldn't find a reliable answer in the library."

The answer is streamed as events, but only after verification: the reader
sees progress while it works, then the verified claims. Streaming raw model
tokens would show claims before anyone checked them.
"""

from __future__ import annotations

import logging
import re
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field

from app.clients.ai_client import generate_structured
from app.schemas.response_schemas import DraftClaim, LibraryDraft, SupportCheck
from app.config import settings
from app.observability import LIBRARY_CACHE
from app.services.access import Requester, can_see_post
from app.services.library_cache import AnswerCache, scope_for
from app.services.library_search import Retrieved, Retriever, search_library

log = logging.getLogger(__name__)

NO_ANSWER = "I couldn't find a reliable answer in the library."
NOT_ADVICE = (
    "These are lessons from other legal-aid organisations' work, not legal advice "
    "for any individual case."
)
HELPLINE = (
    "This sounds like your own legal problem, and the library can't advise on "
    "individual cases. Free legal aid is available: call the NALSA helpline 15100, "
    "or contact your District Legal Services Authority (DLSA) or Taluk Legal "
    "Services Committee. If you are in danger right now, call 112."
)

# ---------------------------------------------------------------------------
# Guardrail: an individual's urgent legal problem
# ---------------------------------------------------------------------------

# First-person phrasing about a current situation. Deliberately conservative:
# a false positive costs a reader one extra helpline message; a false negative
# could mean someone in trouble gets a summary of case studies instead of help.
_PERSONAL = re.compile(
    r"\b(i am|i'm|i was|i have been|my (husband|wife|son|daughter|father|mother|"
    r"landlord|employer|family|brother|sister|child|in-laws)|me and my|help me|what should i do|"
    r"can i|should i|am i)\b",
    re.IGNORECASE,
)
_URGENT = re.compile(
    r"\b(arrest(ed)?|police (took|came|beat)|beat(s|ing)? me|hits? me|threaten|evict(ed|ing)?|"
    r"thrown out|bail|custody|court (date|notice|summons)|tomorrow|tonight|right now|urgent|"
    r"emergency|abuse(d|s)?|violence|dowry|kidnap|missing|suicide|unsafe)\b",
    re.IGNORECASE,
)


def looks_like_personal_legal_problem(question: str) -> bool:
    return bool(_PERSONAL.search(question) and _URGENT.search(question))


# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------

ANSWER_PROMPT = """\
You answer questions from legal-aid organisations using ONLY the library \
excerpts provided. Each excerpt has a label in square brackets: \
[post_id:field].

Rules:
1. Break your answer into short, self-contained claims. Every claim must \
   cite at least one label, copied exactly (without the brackets), whose text \
   directly states what the claim says.
2. Use only what the excerpts say. No outside knowledge, no general legal \
   explanations, no guessing. If the excerpts don't answer the question, \
   return no claims.
3. Never give legal advice for an individual case. Describe what organisations \
   did and learned.
4. If the person is describing their OWN current legal problem (rather than \
   asking how organisations handle such problems), set personal_legal_problem \
   to true and return no claims.
5. Keep each claim to one or two sentences. Three to six claims is usually enough.
"""

VERIFY_PROMPT = """\
You check whether claims are supported by the source text they cite.

For each numbered claim you get the exact text of its cited sources. Mark it \
supported ONLY if the sources state what the claim says. Paraphrase is fine; \
adding facts, numbers, causes or generalisations that the sources don't \
contain is not. When in doubt, mark it unsupported.
"""


def format_sources(retrieved: Retrieved) -> str:
    return "\n\n".join(
        f"[{chunk.label}] ({chunk.title}) {chunk.field.replace('_', ' ')}: {chunk.text}"
        for chunk in retrieved.chunks
    )


# ---------------------------------------------------------------------------
# Verification
# ---------------------------------------------------------------------------


@dataclass
class CheckedClaim:
    text: str
    citations: list[str]  # valid labels only
    rejected_citations: list[str] = field(default_factory=list)
    supported: bool | None = None  # None until the support check ran


def _normalise_label(raw: str) -> str:
    return raw.strip().strip("[]").strip()


def check_citations(claims: list[DraftClaim], retrieved: Retrieved) -> list[CheckedClaim]:
    """Keep only citations that point at an excerpt we actually showed.

    That one test covers three failures: a made-up post id, a field that
    doesn't exist or was empty, and a post this requester may not see (it was
    never retrieved for them, so its labels were never shown).
    """
    checked = []
    for claim in claims:
        labels = [_normalise_label(c) for c in claim.citations]
        valid = [label for label in dict.fromkeys(labels) if retrieved.chunk(label)]
        rejected = [label for label in labels if not retrieved.chunk(label)]
        checked.append(CheckedClaim(claim.text.strip(), valid, rejected))
    return checked


async def check_support(claims: list[CheckedClaim], retrieved: Retrieved) -> None:
    """One model call for all claims; sets `supported` on each."""
    to_check = [c for c in claims if c.citations]
    if not to_check:
        return
    blocks = []
    for number, claim in enumerate(to_check, start=1):
        sources = "\n".join(f"  - {retrieved.chunk(label).text}" for label in claim.citations)
        blocks.append(f"{number}. Claim: {claim.text}\n   Sources:\n{sources}")
    result = await generate_structured(
        system_prompt=VERIFY_PROMPT,
        user_prompt="\n\n".join(blocks),
        output_model=SupportCheck,
        max_output_tokens=2000,
    )
    verdicts = {v.index: v.supported for v in result.verdicts}
    for number, claim in enumerate(to_check, start=1):
        claim.supported = verdicts.get(number, False)  # no verdict = not supported


async def draft_answer(question: str, retrieved: Retrieved) -> LibraryDraft:
    """The model's first draft: claims citing the excerpts it was shown."""
    return await generate_structured(
        system_prompt=ANSWER_PROMPT,
        user_prompt=f"Question: {question}\n\nLibrary excerpts:\n\n{format_sources(retrieved)}",
        output_model=LibraryDraft,
        max_output_tokens=4000,
    )


async def verify_claims(
    claims: list[DraftClaim], retrieved: Retrieved
) -> tuple[list[CheckedClaim], int]:
    """Both checks; returns (claims that survive, number removed)."""
    checked = check_citations(claims, retrieved)
    await check_support(checked, retrieved)
    kept = [c for c in checked if c.citations and c.supported]
    return kept, len(checked) - len(kept)


# ---------------------------------------------------------------------------
# The whole flow, as events
# ---------------------------------------------------------------------------

Embedder = Callable[[str], Awaitable[list[float] | None]]


async def answer_events(
    question: str,
    requester: Requester,
    retriever: Retriever,
    *,
    embed: Embedder,
    cache: AnswerCache | None = None,
) -> AsyncIterator[dict]:
    """Yields {"type": ...} events; the last one is always type "done"."""
    if looks_like_personal_legal_problem(question):
        yield {"type": "helpline", "message": HELPLINE}
        yield {"type": "done", "kind": "helpline", "claims": [], "sources": [], "removed": 0,
               "retrieval_mode": None, "notice": NOT_ADVICE, "cached": False}
        return

    yield {"type": "status", "message": "Searching the library…"}
    # Embed once: the same vector serves the cache lookup and the retrieval.
    try:
        embedding = await embed(question)
    except Exception:  # noqa: BLE001 - lexical search and no cache still work
        log.warning("embedding the question failed", exc_info=True)
        embedding = None

    scope = scope_for(requester)
    if cache is not None and embedding:
        hit = await _cache_hit(cache, scope, embedding, requester, retriever)
        if hit is not None:
            for claim in hit.answer["claims"]:
                yield claim
            yield {**hit.answer["done"], "cached": True}
            return

    async def known_embedding(_question: str) -> list[float] | None:
        return embedding

    retrieved = await search_library(question, requester, retriever, embed=known_embedding)
    if not retrieved.chunks:
        yield {"type": "done", "kind": "no_answer", "message": NO_ANSWER, "claims": [], "sources": [],
               "removed": 0, "retrieval_mode": retrieved.mode, "notice": NOT_ADVICE, "cached": False}
        return

    yield {"type": "status", "message": f"Writing an answer from {len(retrieved.posts)} insights…"}
    draft = await draft_answer(question, retrieved)
    if draft.personal_legal_problem:
        yield {"type": "helpline", "message": HELPLINE}
        yield {"type": "done", "kind": "helpline", "claims": [], "sources": [], "removed": 0,
               "retrieval_mode": retrieved.mode, "notice": NOT_ADVICE, "cached": False}
        return

    yield {"type": "status", "message": "Checking every citation against its source…"}
    kept, removed = await verify_claims(draft.claims, retrieved)
    if removed:
        log.info("library answer: %d of %d claims removed by verification", removed, len(draft.claims))

    if not kept:
        yield {"type": "done", "kind": "no_answer", "message": NO_ANSWER, "claims": [], "sources": [],
               "removed": removed, "retrieval_mode": retrieved.mode, "notice": NOT_ADVICE, "cached": False}
        return

    cited: dict[str, dict] = {}
    claim_events = []
    for claim in kept:
        citations = []
        for label in claim.citations:
            chunk = retrieved.chunk(label)
            source = {"post_id": chunk.post_id, "field": chunk.field, "title": chunk.title}
            cited.setdefault(chunk.post_id, {"post_id": chunk.post_id, "title": chunk.title})
            citations.append(source)
        event = {"type": "claim", "text": claim.text, "citations": citations}
        claim_events.append(event)
        yield event

    done = {"type": "done", "kind": "answer", "claims": [c.text for c in kept],
            "sources": list(cited.values()), "removed": removed,
            "retrieval_mode": retrieved.mode, "notice": NOT_ADVICE}
    yield {**done, "cached": False}

    if cache is not None and embedding:
        try:
            await cache.store(scope, question, embedding, {"claims": claim_events, "done": done}, list(cited))
        except Exception:  # noqa: BLE001 - a cache write must never break an answer
            log.warning("could not store library answer in the cache", exc_info=True)


async def _cache_hit(
    cache: AnswerCache, scope: str, embedding: list[float], requester: Requester, retriever: Retriever
):
    """A cached answer this requester may see, or None."""
    try:
        hit = await cache.lookup(scope, embedding, settings.library_cache_similarity)
    except Exception:  # noqa: BLE001 - a broken cache is just a miss
        log.warning("library cache lookup failed", exc_info=True)
        hit = None
    if hit is not None:
        posts = {str(p["id"]): p for p in await retriever.posts(hit.cited_post_ids)}
        visible = all(pid in posts and can_see_post(posts[pid], requester) for pid in hit.cited_post_ids)
        if visible:
            LIBRARY_CACHE.labels(result="hit").inc()
            await cache.mark_hit(hit.id)
            return hit
    LIBRARY_CACHE.labels(result="miss").inc()
    return None
