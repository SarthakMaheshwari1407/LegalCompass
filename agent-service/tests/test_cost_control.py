"""Circuit breaker, token accounting, the AI guard and the semantic cache flow.

No Redis or database: fakes stand in for both (test_rate_limit.py and the
database tests cover the real ones).
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.clients import ai_client
from app.clients.circuit_breaker import CircuitBreaker
from app.clients.fake_llm import FakeLLMError
from app.schemas.response_schemas import LibraryDraft, SupportCheck
from app.services import ai_guard as guard_module
from app.services import usage
from app.services.access import ANONYMOUS, Requester
from app.services.library_answer import answer_events
from app.services.library_cache import CachedAnswer, scope_for
from app.services.rate_limit import Decision
from tests.test_library import CAMPS, MEMBERS, READER, FakeRetriever

# ---------------------------------------------------------------------------
# Circuit breaker
# ---------------------------------------------------------------------------


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def test_breaker_opens_after_n_failures_and_half_opens_after_cooldown():
    clock = Clock()
    b = CircuitBreaker("m", threshold=3, cooldown_seconds=30, clock=clock)

    for _ in range(3):
        assert b.allow()
        b.record_failure()
    assert b.state == "open" and not b.allow()

    clock.now += 31
    assert b.allow() and b.state == "half_open"
    assert not b.allow()  # only one trial call at a time
    b.record_success()
    assert b.state == "closed" and b.allow()


def test_a_failed_trial_reopens_the_breaker():
    clock = Clock()
    b = CircuitBreaker("m", threshold=1, cooldown_seconds=10, clock=clock)
    b.record_failure()
    clock.now += 11
    assert b.allow()

    b.record_failure()

    assert b.state == "open" and not b.allow()


def test_a_success_resets_the_failure_count():
    b = CircuitBreaker("m", threshold=3)
    b.record_failure()
    b.record_failure()
    b.record_success()
    b.record_failure()

    assert b.state == "closed"


async def test_an_open_breaker_fails_fast_without_calling_the_model(fake_llm):
    ai_client._breakers["fake"] = CircuitBreaker("fake", threshold=2, cooldown_seconds=60)
    fake_llm.fail_next("429", "500")
    for _ in range(2):
        with pytest.raises(FakeLLMError):
            await ai_client.generate_text(system_prompt="s", user_prompt="u", max_output_tokens=5)
    calls = len(fake_llm.calls)

    with pytest.raises(ai_client.AIUnavailable, match="temporarily unavailable"):
        await ai_client.generate_text(system_prompt="s", user_prompt="u", max_output_tokens=5)

    assert len(fake_llm.calls) == calls  # the model was never called


async def test_bad_requests_do_not_open_the_breaker(fake_llm):
    ai_client._breakers["fake"] = CircuitBreaker("fake", threshold=2, cooldown_seconds=60)
    fake_llm.fail_next("400", "400", "400")
    for _ in range(3):
        with pytest.raises(FakeLLMError):
            await ai_client.generate_text(system_prompt="s", user_prompt="u", max_output_tokens=5)

    assert ai_client.breaker("fake").state == "closed"


async def test_the_fallback_model_is_used_while_the_primary_is_failing(monkeypatch):
    monkeypatch.setattr(ai_client, "_models", lambda provider: ("primary", "fallback"))
    ai_client._breakers["primary"] = CircuitBreaker("primary", threshold=2, cooldown_seconds=60)
    called: list[str] = []

    async def call(model):
        called.append(model)
        if model == "primary":
            raise FakeLLMError(503, "overloaded")
        return f"answer from {model}", 10, 5

    results = [await ai_client._call_models("fake", call) for _ in range(3)]

    assert results == ["answer from fallback"] * 3
    # Twice to the primary (then its breaker opened), every time to the fallback.
    assert called == ["primary", "fallback", "primary", "fallback", "fallback"]


# ---------------------------------------------------------------------------
# Token accounting
# ---------------------------------------------------------------------------


async def test_each_call_is_recorded_against_the_context(fake_llm):
    rows: list[usage.UsageRow] = []

    async def sink(row):
        rows.append(row)

    token = usage.set_usage_context(usage.UsageContext(feature="/similar-cases", sink=sink,
                                                       org_id="org-1", user_id="user-1"))
    try:
        await ai_client.generate_text(system_prompt="system " * 40, user_prompt="question", max_output_tokens=5)
    finally:
        usage.reset_usage_context(token)

    [row] = rows
    assert (row.org_id, row.user_id, row.feature, row.model) == ("org-1", "user-1", "/similar-cases", "fake")
    assert row.input_tokens > 0 and row.output_tokens > 0
    assert row.cost_usd == usage.estimate_cost(row.input_tokens, row.output_tokens)


async def test_failed_calls_and_calls_without_context_record_nothing(fake_llm):
    rows = []

    async def sink(row):
        rows.append(row)

    await ai_client.generate_text(system_prompt="s", user_prompt="u", max_output_tokens=5)  # no context
    token = usage.set_usage_context(usage.UsageContext(feature="f", sink=sink))
    try:
        fake_llm.fail_next("429")
        with pytest.raises(FakeLLMError):
            await ai_client.generate_text(system_prompt="s", user_prompt="u", max_output_tokens=5)
    finally:
        usage.reset_usage_context(token)

    assert rows == []


def test_cost_estimate_uses_the_configured_prices():
    expected = round(1_000_000 * usage.settings.llm_price_input_per_mtok / 1_000_000
                     + 500_000 * usage.settings.llm_price_output_per_mtok / 1_000_000, 6)

    assert usage.estimate_cost(1_000_000, 500_000) == expected


# ---------------------------------------------------------------------------
# The AI guard (fake limiter, requester and budget)
# ---------------------------------------------------------------------------


class FakeRequest:
    def __init__(self, body):
        self.body = body
        self.url = SimpleNamespace(path="/similar-cases")

    async def json(self):
        return self.body


@pytest.fixture
def guard(monkeypatch):
    state = {"decision": Decision(True, 0), "budget": None, "limiter_error": None, "buckets": None}

    class Limiter:
        async def take(self, buckets):
            state["buckets"] = buckets
            if state["limiter_error"]:
                raise state["limiter_error"]
            return state["decision"]

    async def requester(requester_id):
        role = "org" if requester_id.startswith("0rg") else "individual"
        return Requester(id=requester_id, role=role)

    async def budget(client, org_id):
        return state["budget"]

    monkeypatch.setattr(guard_module, "limiter", lambda: Limiter())
    monkeypatch.setattr(guard_module, "load_requester", requester)
    monkeypatch.setattr(guard_module, "get_supabase_admin_client", lambda: None)
    monkeypatch.setattr(guard_module.usage, "budget_status_rest", budget)
    return state


async def call_guard(requester_id):
    await guard_module.ai_guard(FakeRequest({"requester_id": requester_id}))


async def test_guard_requires_a_requester(guard):
    with pytest.raises(HTTPException) as raised:
        await guard_module.ai_guard(FakeRequest({}))
    assert raised.value.status_code == 401


async def test_guard_checks_both_user_and_org_buckets_for_an_org(guard):
    await call_guard("0rg-123")

    assert [b.key for b in guard["buckets"]] == ["rl:ai:user:0rg-123", "rl:ai:org:0rg-123"]


async def test_guard_returns_429_with_retry_after(guard):
    guard["decision"] = Decision(False, 7)

    with pytest.raises(HTTPException) as raised:
        await call_guard("user-1")

    assert raised.value.status_code == 429
    assert raised.value.headers == {"Retry-After": "7"}


async def test_guard_fails_closed_when_redis_is_down(guard):
    guard["limiter_error"] = ConnectionError("redis down")

    with pytest.raises(HTTPException) as raised:
        await call_guard("user-1")

    assert raised.value.status_code == 503


async def test_guard_refuses_once_the_monthly_budget_is_used(guard):
    guard["budget"] = usage.BudgetStatus(spent_usd=5.01, budget_usd=5.00)

    with pytest.raises(HTTPException) as raised:
        await call_guard("0rg-123")

    assert raised.value.status_code == 402
    assert "monthly AI budget ($5.00)" in raised.value.detail


# ---------------------------------------------------------------------------
# Semantic cache flow (in-memory cache)
# ---------------------------------------------------------------------------


class MemoryCache:
    def __init__(self):
        self.rows: list[dict] = []

    async def lookup(self, scope, embedding, min_similarity):
        for i, row in enumerate(self.rows):
            if row["scope"] == scope and row["embedding"] == embedding:
                return CachedAnswer(i, row["answer"], row["cited"], 1.0)
        return None

    async def store(self, scope, question, embedding, answer, cited_post_ids):
        self.rows.append({"scope": scope, "embedding": embedding, "answer": answer, "cited": cited_post_ids})

    async def mark_hit(self, cache_id):
        self.rows[cache_id]["hits"] = self.rows[cache_id].get("hits", 0) + 1


async def same_vector(question):
    return [0.5, 0.5]


def script_answer(fake_llm, post):
    fake_llm.respond_with(LibraryDraft, lambda _: {"claims": [
        {"text": "Weekly camps were held.", "citations": [f"{post['id']}:problem"]},
    ]})
    fake_llm.respond_with(SupportCheck, lambda _: {"verdicts": [{"index": 1, "supported": True}]})


async def ask(question, requester, retriever, cache):
    return [e async for e in answer_events(question, requester, retriever, embed=same_vector, cache=cache)]


async def test_a_similar_question_is_answered_from_the_cache(fake_llm):
    script_answer(fake_llm, CAMPS)
    cache, retriever = MemoryCache(), FakeRetriever([CAMPS])

    first = await ask("How did camps work?", READER, retriever, cache)
    calls_after_first = len(fake_llm.calls)
    second = await ask("How did the camps work out?", READER, retriever, cache)

    assert first[-1]["cached"] is False and second[-1]["cached"] is True
    assert [e["text"] for e in second if e["type"] == "claim"] == ["Weekly camps were held."]
    assert len(fake_llm.calls) == calls_after_first  # no model calls for the hit
    assert cache.rows[0]["hits"] == 1


async def test_a_cached_answer_is_not_served_to_someone_who_cannot_see_its_sources(fake_llm):
    script_answer(fake_llm, MEMBERS)
    member = Requester(id=str(uuid.uuid4()), role="org", verified_org=True)
    cache, retriever = MemoryCache(), FakeRetriever([MEMBERS])
    await ask("members-only practice?", member, retriever, cache)
    # Force the same scope to prove the per-post re-check, not the scope, protects it.
    cache.rows[0]["scope"] = scope_for(READER)

    events = await ask("members-only practice?", READER, retriever, cache)

    assert events[-1]["cached"] is False


async def test_no_answer_is_never_cached(fake_llm):
    cache = MemoryCache()

    await ask("anything at all", ANONYMOUS, FakeRetriever([]), cache)

    assert cache.rows == []


def test_cache_scopes_follow_visibility():
    assert scope_for(ANONYMOUS) == "anon"
    assert scope_for(READER) == "registered"
    assert scope_for(Requester(id="x", role="org", verified_org=True)) == "verified_org"
    assert scope_for(Requester(id="x", role="admin")) == "admin"
