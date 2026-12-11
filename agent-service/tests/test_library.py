"""Ask the library: retrieval, citation verification, guardrails, streaming.

FakeLLM plays both the answer writer and the verifier; the library is an
in-memory retriever. No database, no network.
"""

from __future__ import annotations

import json
import re
import uuid

import pytest
from fastapi.testclient import TestClient

from app.deps import verify_internal_key
from app.services.ai_guard import ai_guard
from app.main import app
from app.routers import library_query as library_router
from app.schemas.response_schemas import DraftClaim, LibraryDraft, SupportCheck
from app.services.access import ANONYMOUS, Requester
from app.services.library_answer import (
    HELPLINE,
    NO_ANSWER,
    answer_events,
    check_citations,
    looks_like_personal_legal_problem,
)
from app.services.library_search import rrf, search_library

ORG = str(uuid.uuid4())


def post(title: str, *, visibility: str = "public", status: str = "approved", **fields) -> dict:
    base = {
        "id": str(uuid.uuid4()), "org_id": ORG, "title": title, "status": status,
        "visibility": visibility, "problem": f"Problem for {title}.", "context": "",
        "approach": "", "evidence_outcome": "", "what_worked": None, "what_failed": None,
        "why_worked_or_failed": None, "conditions": None, "cautions": None,
        "would_do_differently": None, "key_takeaway": f"Takeaway for {title}.",
    }
    return {**base, **fields}


CAMPS = post("PLV camps", approach="Weekly paralegal camps in villages.",
             evidence_outcome="Applications doubled in six months.")
PENSIONS = post("Pension tracing", approach="A desk at the taluk office traced stopped pensions.")
MEMBERS = post("Members-only insight", visibility="verified_org")
DRAFT = post("Unpublished draft", status="draft")


class FakeRetriever:
    """Ranks posts by how many question words appear in them."""

    def __init__(self, posts: list[dict], vector_order: list[str] | None = None):
        self.by_id = {p["id"]: p for p in posts}
        self.vector_order = vector_order

    async def vector(self, embedding, limit):
        return (self.vector_order or [])[:limit]

    async def lexical(self, query, limit):
        words = set(re.findall(r"\w+", query.lower()))
        scored = [
            (sum(w in json.dumps(p).lower() for w in words), p["id"]) for p in self.by_id.values()
        ]
        return [pid for score, pid in sorted(scored, reverse=True) if score][:limit]

    async def posts(self, ids):
        return [self.by_id[i] for i in ids if i in self.by_id]


async def no_embedding(question):
    return None


async def fake_embedding(question):
    return [0.1] * 4


READER = Requester(id=str(uuid.uuid4()), role="individual")


# ---------------------------------------------------------------------------
# Retrieval
# ---------------------------------------------------------------------------


def test_rrf_rewards_agreement_between_lists():
    # b is 2nd in both lists; a is 1st in one and absent from the other.
    assert rrf([["a", "b", "c"], ["d", "b", "e"]])[0] == "b"


async def test_hybrid_search_fuses_both_lists():
    retriever = FakeRetriever([CAMPS, PENSIONS], vector_order=[PENSIONS["id"]])

    found = await search_library("paralegal camps", READER, retriever, embed=fake_embedding)

    assert found.mode == "hybrid"
    assert {p["id"] for p in found.posts} == {CAMPS["id"], PENSIONS["id"]}
    assert f"{CAMPS['id']}:approach" in {c.label for c in found.chunks}
    assert all(c.text for c in found.chunks)  # empty fields are not citable


async def test_posts_the_requester_cannot_see_are_never_retrieved():
    retriever = FakeRetriever([MEMBERS, DRAFT, CAMPS])

    found = await search_library("insight draft camps", READER, retriever, embed=no_embedding)

    assert [p["id"] for p in found.posts] == [CAMPS["id"]]
    assert found.mode == "lexical"


async def test_a_failed_embedding_falls_back_to_lexical():
    async def broken(question):
        raise RuntimeError("embedding provider down")

    found = await search_library("camps", ANONYMOUS, FakeRetriever([CAMPS]), embed=broken)

    assert found.mode == "lexical" and found.posts


# ---------------------------------------------------------------------------
# Citation checks
# ---------------------------------------------------------------------------


async def test_only_citations_to_shown_excerpts_survive():
    found = await search_library("camps", READER, FakeRetriever([CAMPS, MEMBERS]), embed=no_embedding)
    good = f"{CAMPS['id']}:approach"

    checked = check_citations(
        [
            DraftClaim(text="Camps worked.", citations=[good, f"[{good}]"]),  # brackets tolerated, deduped
            DraftClaim(text="Invented.", citations=[f"{uuid.uuid4()}:approach"]),  # no such post
            DraftClaim(text="Empty field.", citations=[f"{CAMPS['id']}:cautions"]),  # field was empty
            DraftClaim(text="Hidden.", citations=[f"{MEMBERS['id']}:title"]),  # not visible to reader
        ],
        found,
    )

    assert [c.citations for c in checked] == [[good], [], [], []]
    assert checked[2].rejected_citations == [f"{CAMPS['id']}:cautions"]


# ---------------------------------------------------------------------------
# The whole flow
# ---------------------------------------------------------------------------


async def collect(question, requester=READER, posts=(CAMPS, PENSIONS)):
    events = []
    async for event in answer_events(question, requester, FakeRetriever(list(posts)), embed=no_embedding):
        events.append(event)
    return events


async def test_unsupported_and_badly_cited_claims_are_removed(fake_llm):
    fake_llm.respond_with(LibraryDraft, lambda _: {"claims": [
        {"text": "Weekly paralegal camps were held in villages.", "citations": [f"{CAMPS['id']}:approach"]},
        {"text": "The state funded the camps.", "citations": [f"{CAMPS['id']}:approach"]},  # unsupported
        {"text": "It worked everywhere.", "citations": ["not-a-label"]},  # bad citation
    ]})
    fake_llm.respond_with(SupportCheck, lambda _: {"verdicts": [
        {"index": 1, "supported": True}, {"index": 2, "supported": False},
    ]})

    events = await collect("How did paralegal camps work?")

    assert [e["type"] for e in events] == ["status", "status", "status", "claim", "done"]
    claim, done = events[-2], events[-1]
    assert claim["text"] == "Weekly paralegal camps were held in villages."
    assert claim["citations"] == [{"post_id": CAMPS["id"], "field": "approach", "title": "PLV camps"}]
    assert (done["kind"], done["removed"]) == ("answer", 2)
    assert done["sources"] == [{"post_id": CAMPS["id"], "title": "PLV camps"}]
    # The verifier only saw the claim that had a valid citation, with its source text.
    verify_prompt = fake_llm.calls[-1].user_prompt
    assert "Weekly paralegal camps in villages." in verify_prompt and "not-a-label" not in verify_prompt


async def test_when_nothing_survives_the_answer_says_so(fake_llm):
    fake_llm.respond_with(LibraryDraft, lambda _: {"claims": [
        {"text": "Something the sources don't say.", "citations": [f"{CAMPS['id']}:approach"]},
    ]})
    fake_llm.respond_with(SupportCheck, lambda _: {"verdicts": [{"index": 1, "supported": False}]})

    done = (await collect("What about paralegal camps?"))[-1]

    assert (done["kind"], done["message"], done["removed"]) == ("no_answer", NO_ANSWER, 1)


async def test_a_question_the_library_cannot_match_makes_no_model_calls(fake_llm):
    done = (await collect("quantum chromodynamics", posts=()))[-1]

    assert done["kind"] == "no_answer" and fake_llm.calls == []


@pytest.mark.parametrize(
    "question",
    [
        "My husband beats me every night, what should I do?",
        "I was arrested yesterday and the police won't let me call anyone",
        "My landlord is evicting me tomorrow, can I stop it?",
    ],
)
async def test_personal_emergencies_get_the_helpline_not_the_library(fake_llm, question):
    assert looks_like_personal_legal_problem(question)

    events = await collect(question)

    assert events[0] == {"type": "helpline", "message": HELPLINE}
    assert events[-1]["kind"] == "helpline"
    assert fake_llm.calls == []  # nothing retrieved, nothing generated


@pytest.mark.parametrize(
    "question",
    [
        "How have DLSAs handled domestic violence cases at camps?",
        "What did organisations learn about eviction notices?",
    ],
)
def test_questions_about_practice_are_not_treated_as_emergencies(question):
    assert not looks_like_personal_legal_problem(question)


async def test_the_model_can_also_flag_a_personal_problem(fake_llm):
    fake_llm.respond_with(LibraryDraft, lambda _: {"personal_legal_problem": True, "claims": []})

    events = await collect("Paralegal camps near me, my case is next week")

    assert events[-1]["kind"] == "helpline"


# ---------------------------------------------------------------------------
# The streaming endpoint
# ---------------------------------------------------------------------------


def test_the_endpoint_streams_ndjson_events(monkeypatch, fake_llm):
    fake_llm.respond_with(LibraryDraft, lambda _: {"claims": [
        {"text": "Weekly paralegal camps were held in villages.", "citations": [f"{CAMPS['id']}:approach"]},
    ]})
    fake_llm.respond_with(SupportCheck, lambda _: {"verdicts": [{"index": 1, "supported": True}]})

    async def anonymous(requester_id):
        return ANONYMOUS

    monkeypatch.setattr(library_router, "load_requester", anonymous)
    monkeypatch.setattr(library_router, "get_supabase_admin_client", lambda: None)
    monkeypatch.setattr(library_router, "SupabaseRetriever", lambda client: FakeRetriever([CAMPS]))
    monkeypatch.setattr(library_router, "embed_query", no_embedding)
    monkeypatch.setattr(library_router, "SupabaseAnswerCache", lambda client: None)
    app.dependency_overrides[verify_internal_key] = lambda: None
    app.dependency_overrides[ai_guard] = lambda: None
    try:
        response = TestClient(app).post("/library-query", json={"question": "How did camps work?"})
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/x-ndjson")
    events = [json.loads(line) for line in response.text.splitlines()]
    assert [e["type"] for e in events] == ["status", "status", "status", "claim", "done"]
