"""Provider-neutral text and structured-output generation.

Gemini is the default for the hackathon deployment. Anthropic remains an
optional provider so changing providers later is an environment change rather
than another rewrite of every service. AI_PROVIDER=fake swaps in FakeLLM
(app/clients/fake_llm.py) for tests, load tests and demos: no network, no key.

Around every call (Step 16):
  * models are tried in order: the configured model, then the fallback;
  * each model has a circuit breaker (circuit_breaker.py). A model whose
    breaker is open is skipped, and if every model is open the call fails at
    once with AIUnavailable ("AI temporarily unavailable"), without waiting
    on a provider that is down;
  * token usage and estimated cost are recorded (services/usage.py);
  * the outcome is counted in llm_calls_total.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable
from functools import lru_cache
from typing import Any, TypeVar

from pydantic import BaseModel

from app.clients.circuit_breaker import CircuitBreaker
from app.clients.fake_llm import get_fake_llm
from app.config import settings
from app.observability import LLM_CALLS, llm_outcome
from app.services import usage

OutputModel = TypeVar("OutputModel", bound=BaseModel)


class AIUnavailable(Exception):
    """Every model's circuit breaker is open: don't call, fail fast."""

    def __init__(self) -> None:
        super().__init__("AI is temporarily unavailable. Please try again in a minute.")


def _require_provider() -> str:
    provider = settings.ai_provider
    if provider == "fake":
        return provider
    if provider not in {"gemini", "anthropic"}:
        raise RuntimeError("AI_PROVIDER must be 'gemini', 'anthropic' or 'fake'.")
    if provider == "gemini" and not settings.gemini_api_key:
        raise RuntimeError(
            "GEMINI_API_KEY is not configured. Set it in the repository-root "
            ".env (or agent-service/.env) before calling an AI route."
        )
    if provider == "anthropic" and not settings.anthropic_api_key:
        raise RuntimeError(
            "ANTHROPIC_API_KEY is not configured. Set it in the repository-root "
            ".env (or agent-service/.env) before calling an AI route."
        )
    return provider


@lru_cache(maxsize=1)
def _gemini_client():
    from google import genai

    return genai.Client(api_key=settings.gemini_api_key)


def _models(provider: str) -> tuple[str, ...]:
    if provider == "fake":
        return ("fake",)
    if provider == "anthropic":
        return (settings.claude_model,)
    return tuple(
        dict.fromkeys(m for m in (settings.gemini_model, settings.gemini_fallback_model) if m)
    )


def _gemini_config(**kwargs):
    from google.genai import types

    return types.GenerateContentConfig(
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        **kwargs,
    )


# ---------------------------------------------------------------------------
# Circuit breakers and the model loop
# ---------------------------------------------------------------------------

_breakers: dict[str, CircuitBreaker] = {}


def breaker(model: str) -> CircuitBreaker:
    if model not in _breakers:
        _breakers[model] = CircuitBreaker(
            model,
            threshold=settings.llm_breaker_failures,
            cooldown_seconds=settings.llm_breaker_cooldown_seconds,
        )
    return _breakers[model]


def reset_breakers() -> None:
    """Forget all breaker state (tests)."""
    _breakers.clear()


def is_outage(error: BaseException) -> bool:
    """Failures that say the provider is struggling: rate limits, 5xx,
    timeouts, dropped connections. A 400 means OUR request was bad: it is not
    the provider's fault and must not open the breaker."""
    if isinstance(error, (TimeoutError, ConnectionError)):
        return True
    code = getattr(error, "code", None) or getattr(error, "status_code", None)
    return code == 429 or (isinstance(code, int) and code >= 500)


async def _call_models(provider: str, call: Callable[[str], Awaitable[tuple[Any, int, int]]]) -> Any:
    """Try each model in order; returns the first successful result."""
    last_error: Exception | None = None
    tried = False
    for model in _models(provider):
        model_breaker = breaker(model)
        if not model_breaker.allow():
            continue
        tried = True
        try:
            result, input_tokens, output_tokens = await call(model)
        except Exception as exc:
            if is_outage(exc):
                model_breaker.record_failure()
                last_error = exc
                continue  # try the fallback model
            model_breaker.record_success()  # the provider answered; our request was wrong
            raise
        model_breaker.record_success()
        await usage.record_call(model, input_tokens, output_tokens)
        return result
    if not tried:
        raise AIUnavailable()
    assert last_error is not None
    raise last_error


def _gemini_tokens(response) -> tuple[int, int]:
    meta = getattr(response, "usage_metadata", None)
    return (getattr(meta, "prompt_token_count", 0) or 0, getattr(meta, "candidates_token_count", 0) or 0)


# ---------------------------------------------------------------------------
# One model call per provider
# ---------------------------------------------------------------------------


async def _structured_once(provider, model, system_prompt, user_prompt, output_model, max_output_tokens):
    if provider == "fake":
        result = await get_fake_llm().generate_structured(
            system_prompt=system_prompt, user_prompt=user_prompt,
            output_model=output_model, max_output_tokens=max_output_tokens,
        )
        return result, usage.rough_tokens(system_prompt + user_prompt), usage.rough_tokens(result.model_dump_json())

    if provider == "gemini":
        response = await _gemini_client().aio.models.generate_content(
            model=model,
            contents=user_prompt,
            config=_gemini_config(
                system_instruction=system_prompt,
                max_output_tokens=max_output_tokens,
                temperature=0.1,
                response_mime_type="application/json",
                response_schema=output_model,
            ),
        )
        parsed = response.parsed
        if isinstance(parsed, output_model):
            result = parsed
        elif parsed is not None:
            result = output_model.model_validate(parsed)
        elif response.text:
            result = output_model.model_validate_json(response.text)
        else:
            raise RuntimeError("Gemini returned no structured output.")
        return (result, *_gemini_tokens(response))

    from app.clients.claude_client import get_async_claude_client

    response = await get_async_claude_client().messages.parse(
        model=model,
        max_tokens=max_output_tokens,
        system=system_prompt,
        messages=[{"role": "user", "content": user_prompt}],
        output_format=output_model,
    )
    if response.parsed_output is None:
        raise RuntimeError("Anthropic returned no structured output.")
    return response.parsed_output, response.usage.input_tokens, response.usage.output_tokens


async def _text_once(provider, model, system_prompt, user_prompt, max_output_tokens):
    if provider == "fake":
        text = await get_fake_llm().generate_text(
            system_prompt=system_prompt, user_prompt=user_prompt, max_output_tokens=max_output_tokens
        )
        return text, usage.rough_tokens(system_prompt + user_prompt), usage.rough_tokens(text)

    if provider == "gemini":
        response = await _gemini_client().aio.models.generate_content(
            model=model,
            contents=user_prompt,
            config=_gemini_config(
                system_instruction=system_prompt, max_output_tokens=max_output_tokens, temperature=0.2
            ),
        )
        if not response.text:
            raise RuntimeError("Gemini returned no text output.")
        return (response.text.strip(), *_gemini_tokens(response))

    from app.clients.claude_client import get_async_claude_client

    response = await get_async_claude_client().messages.create(
        model=model,
        max_tokens=max_output_tokens,
        system=system_prompt,
        messages=[{"role": "user", "content": user_prompt}],
    )
    text = "".join(block.text for block in response.content if block.type == "text").strip()
    return text, response.usage.input_tokens, response.usage.output_tokens


# ---------------------------------------------------------------------------
# Public entry points
# ---------------------------------------------------------------------------


def _count(error: BaseException | None) -> None:
    LLM_CALLS.labels(outcome=llm_outcome(error)).inc()


async def generate_structured(
    *,
    system_prompt: str,
    user_prompt: str,
    output_model: type[OutputModel],
    max_output_tokens: int,
) -> OutputModel:
    """Generate and validate one schema-constrained response."""
    provider = _require_provider()
    try:
        result = await _call_models(
            provider,
            lambda model: _structured_once(
                provider, model, system_prompt, user_prompt, output_model, max_output_tokens
            ),
        )
    except Exception as exc:
        _count(exc)
        raise
    _count(None)
    return result


async def generate_text(*, system_prompt: str, user_prompt: str, max_output_tokens: int) -> str:
    provider = _require_provider()
    try:
        result = await _call_models(
            provider, lambda model: _text_once(provider, model, system_prompt, user_prompt, max_output_tokens)
        )
    except Exception as exc:
        _count(exc)
        raise
    _count(None)
    return result


async def stream_text(
    *, system_prompt: str, user_prompt: str, max_output_tokens: int
) -> AsyncIterator[str]:
    """Stream text. Falls back to the next model only before anything has been
    sent: once the reader has seen words, switching model would garble them."""
    provider = _require_provider()
    error: Exception | None = None
    try:
        tried = False
        for model in _models(provider):
            model_breaker = breaker(model)
            if not model_breaker.allow():
                continue
            tried = True
            emitted: list[str] = []
            try:
                async for text in _stream_once(provider, model, system_prompt, user_prompt, max_output_tokens):
                    emitted.append(text)
                    yield text
            except Exception as exc:
                if is_outage(exc):
                    model_breaker.record_failure()
                else:
                    model_breaker.record_success()
                if emitted or not is_outage(exc):
                    raise
                error = exc
                continue
            model_breaker.record_success()
            await usage.record_call(
                model, usage.rough_tokens(system_prompt + user_prompt), usage.rough_tokens("".join(emitted))
            )
            error = None
            break
        else:
            if not tried:
                raise AIUnavailable()
            assert error is not None
            raise error
    except Exception as exc:
        _count(exc)
        raise
    _count(None)


async def _stream_once(provider, model, system_prompt, user_prompt, max_output_tokens) -> AsyncIterator[str]:
    if provider == "fake":
        async for text in get_fake_llm().stream_text(
            system_prompt=system_prompt, user_prompt=user_prompt, max_output_tokens=max_output_tokens
        ):
            yield text
        return

    if provider == "gemini":
        stream = await _gemini_client().aio.models.generate_content_stream(
            model=model,
            contents=user_prompt,
            config=_gemini_config(
                system_instruction=system_prompt, max_output_tokens=max_output_tokens, temperature=0.2
            ),
        )
        async for chunk in stream:
            if chunk.text:
                yield chunk.text
        return

    from app.clients.claude_client import get_async_claude_client

    async with get_async_claude_client().messages.stream(
        model=model,
        max_tokens=max_output_tokens,
        system=system_prompt,
        messages=[{"role": "user", "content": user_prompt}],
    ) as stream:
        async for text in stream.text_stream:
            yield text
