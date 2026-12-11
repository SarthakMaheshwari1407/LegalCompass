"""FakeLLM behaves like a provider: same interface, controllable failures."""

from __future__ import annotations

import time

import pytest

from app.clients import ai_client
from app.clients.fake_llm import FakeLLMConfig, FakeLLMError, placeholder_for, reset_fake_llm
from app.schemas.response_schemas import RedactionChunkResult, StructuredInsight


async def test_ai_client_routes_to_the_fake(fake_llm):
    text = await ai_client.generate_text(
        system_prompt="sys", user_prompt="hello", max_output_tokens=10
    )

    assert text == "Fake response from the test LLM."
    assert [c.kind for c in fake_llm.calls] == ["text"]
    assert fake_llm.calls[0].user_prompt == "hello"


async def test_structured_default_is_a_valid_model():
    insight = await ai_client.generate_structured(
        system_prompt="s", user_prompt="u", output_model=StructuredInsight, max_output_tokens=10
    )

    assert isinstance(insight, StructuredInsight)
    assert insight.confidence == "high"  # first Literal option
    assert insight.what_worked is None  # optional fields keep their defaults


async def test_canned_structured_answer(fake_llm):
    fake_llm.respond_with(
        RedactionChunkResult,
        lambda prompt: {"redacted_text": prompt.upper(), "residual_risk": "low"},
    )

    result = await ai_client.generate_structured(
        system_prompt="s", user_prompt="abc", output_model=RedactionChunkResult, max_output_tokens=10
    )

    assert result.redacted_text == "ABC"
    assert result.residual_risk == "low"


async def test_stream_text_yields_the_whole_answer(fake_llm):
    fake_llm.respond_with_text(lambda _prompt: "one two three")

    pieces = [
        piece
        async for piece in ai_client.stream_text(
            system_prompt="s", user_prompt="u", max_output_tokens=10
        )
    ]

    assert "".join(pieces).strip() == "one two three"


@pytest.mark.parametrize(
    ("error_type", "expected_code"), [("429", 429), ("500", 500), ("400", 400)]
)
async def test_queued_http_errors_carry_a_status_code(fake_llm, error_type, expected_code):
    fake_llm.fail_next(error_type)

    with pytest.raises(FakeLLMError) as raised:
        await ai_client.generate_text(system_prompt="s", user_prompt="u", max_output_tokens=10)

    assert raised.value.code == expected_code


async def test_queued_errors_run_in_order_then_calls_succeed(fake_llm):
    fake_llm.fail_next("timeout", "429")

    with pytest.raises(TimeoutError):
        await ai_client.generate_text(system_prompt="s", user_prompt="u", max_output_tokens=10)
    with pytest.raises(FakeLLMError):
        await ai_client.generate_text(system_prompt="s", user_prompt="u", max_output_tokens=10)
    assert await ai_client.generate_text(system_prompt="s", user_prompt="u", max_output_tokens=10)


async def test_failure_rate_is_repeatable_with_a_seed():
    async def run_once() -> list[bool]:
        reset_fake_llm(FakeLLMConfig(failure_rate=0.5, seed=7))
        results = []
        for _ in range(20):
            try:
                await ai_client.generate_text(system_prompt="s", user_prompt="u", max_output_tokens=1)
                results.append(True)
            except FakeLLMError:
                results.append(False)
        return results

    first, second = await run_once(), await run_once()
    assert first == second
    assert True in first and False in first  # 50% really does mix both


async def test_latency_is_applied():
    reset_fake_llm(FakeLLMConfig(latency_seconds=0.2))

    started = time.perf_counter()
    await ai_client.generate_text(system_prompt="s", user_prompt="u", max_output_tokens=1)

    # asyncio may fire a timer up to one clock tick early (~16ms on Windows),
    # so allow a little slack rather than asserting the exact delay.
    assert time.perf_counter() - started >= 0.15


def test_config_from_env(monkeypatch):
    monkeypatch.setenv("FAKE_LLM_LATENCY_MS", "250")
    monkeypatch.setenv("FAKE_LLM_FAILURE_RATE", "0.2")
    monkeypatch.setenv("FAKE_LLM_ERRORS", "timeout, 500")
    monkeypatch.setenv("FAKE_LLM_SEED", "3")

    config = FakeLLMConfig.from_env()

    assert config == FakeLLMConfig(
        latency_seconds=0.25, failure_rate=0.2, error_types=("timeout", "500"), seed=3
    )


def test_config_rejects_unknown_error_types():
    with pytest.raises(ValueError):
        FakeLLMConfig(error_types=("418",))  # type: ignore[arg-type]


def test_placeholder_respects_minimums():
    from app.schemas.response_schemas import SimilarCaseRanking

    assert placeholder_for(SimilarCaseRanking)["relevance"] == 0
