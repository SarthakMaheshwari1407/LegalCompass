"""A stand-in LLM for tests, load tests and demos. Never touches the network.

Selected with AI_PROVIDER=fake. It has the same three calls as ai_client
(generate_structured, generate_text, stream_text), so services cannot tell it
apart from Gemini.

Things a real provider does that this can imitate:

  * latency       — FAKE_LLM_LATENCY_MS (default 0) is slept before each call
  * failures      — FAKE_LLM_FAILURE_RATE (0.0–1.0) of calls raise an error
  * error types   — FAKE_LLM_ERRORS, a comma list of: timeout, 429, 500, 400
                    (default "429"); one is picked at random per failure
  * determinism   — FAKE_LLM_SEED makes the random failures repeatable

Tests usually skip the env vars and use the methods instead: `respond_with`
for a canned answer, `fail_next` for an exact sequence of errors.
"""

from __future__ import annotations

import asyncio
import os
import random
import types
import typing
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from typing import Any, Literal, TypeVar

from pydantic import BaseModel

OutputModel = TypeVar("OutputModel", bound=BaseModel)

ErrorType = Literal["timeout", "429", "500", "400"]
ERROR_TYPES: tuple[ErrorType, ...] = ("timeout", "429", "500", "400")

_ERROR_MESSAGES = {
    429: "Resource exhausted (fake rate limit).",
    500: "Internal error (fake server error).",
    400: "Invalid argument (fake bad request).",
}


class FakeLLMError(Exception):
    """An HTTP-style provider error.

    It carries `.code` like google.genai's APIError does, so code that sorts
    errors into retryable (429, 5xx) and permanent (4xx) treats both the same.
    """

    def __init__(self, code: int, message: str):
        super().__init__(f"{code} {message}")
        self.code = code
        self.message = message


def make_error(error_type: ErrorType) -> Exception:
    if error_type == "timeout":
        return TimeoutError("Fake LLM call timed out.")
    code = int(error_type)
    return FakeLLMError(code, _ERROR_MESSAGES[code])


@dataclass(frozen=True)
class FakeLLMConfig:
    latency_seconds: float = 0.0
    failure_rate: float = 0.0
    error_types: tuple[ErrorType, ...] = ("429",)
    seed: int | None = None

    def __post_init__(self) -> None:
        if not 0.0 <= self.failure_rate <= 1.0:
            raise ValueError("failure_rate must be between 0 and 1.")
        unknown = [e for e in self.error_types if e not in ERROR_TYPES]
        if unknown or not self.error_types:
            raise ValueError(f"error_types must be a non-empty subset of {ERROR_TYPES}.")

    @classmethod
    def from_env(cls) -> FakeLLMConfig:
        errors = os.getenv("FAKE_LLM_ERRORS", "429")
        seed = os.getenv("FAKE_LLM_SEED")
        return cls(
            latency_seconds=float(os.getenv("FAKE_LLM_LATENCY_MS", "0")) / 1000,
            failure_rate=float(os.getenv("FAKE_LLM_FAILURE_RATE", "0")),
            error_types=tuple(e.strip() for e in errors.split(",") if e.strip()),  # type: ignore[misc]
            seed=int(seed) if seed else None,
        )


@dataclass
class FakeCall:
    """One recorded call, so tests can assert what the service asked for."""

    kind: Literal["structured", "text", "stream"]
    system_prompt: str
    user_prompt: str
    output_model: type[BaseModel] | None = None


@dataclass
class FakeLLM:
    config: FakeLLMConfig = field(default_factory=FakeLLMConfig)
    calls: list[FakeCall] = field(default_factory=list)

    def __post_init__(self) -> None:
        self._random = random.Random(self.config.seed)
        self._queued_errors: list[ErrorType] = []
        self._structured: dict[type[BaseModel], Callable[[str], Any]] = {}
        self._text: Callable[[str], str] = lambda _prompt: "Fake response from the test LLM."

    # ----- test controls -------------------------------------------------

    def respond_with(self, output_model: type[BaseModel], responder: Callable[[str], Any]) -> None:
        """Answer every request for `output_model` with responder(user_prompt).

        The responder may return a model instance or a plain dict.
        """
        self._structured[output_model] = responder

    def respond_with_text(self, responder: Callable[[str], str]) -> None:
        self._text = responder

    def fail_next(self, *error_types: ErrorType) -> None:
        """Make the next calls fail with exactly these errors, in order."""
        self._queued_errors.extend(error_types)

    # ----- the ai_client interface ---------------------------------------

    async def generate_structured(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        output_model: type[OutputModel],
        max_output_tokens: int,
    ) -> OutputModel:
        await self._before_call(FakeCall("structured", system_prompt, user_prompt, output_model))
        responder = self._structured.get(output_model)
        if responder is None:
            return output_model.model_validate(placeholder_for(output_model))
        answer = responder(user_prompt)
        if isinstance(answer, output_model):
            return answer
        return output_model.model_validate(answer)

    async def generate_text(
        self, *, system_prompt: str, user_prompt: str, max_output_tokens: int
    ) -> str:
        await self._before_call(FakeCall("text", system_prompt, user_prompt))
        return self._text(user_prompt)

    async def stream_text(
        self, *, system_prompt: str, user_prompt: str, max_output_tokens: int
    ) -> AsyncIterator[str]:
        await self._before_call(FakeCall("stream", system_prompt, user_prompt))
        for word in self._text(user_prompt).split(" "):
            yield word + " "

    # ----- internals -----------------------------------------------------

    async def _before_call(self, call: FakeCall) -> None:
        self.calls.append(call)
        if self.config.latency_seconds:
            await asyncio.sleep(self.config.latency_seconds)
        if self._queued_errors:
            raise make_error(self._queued_errors.pop(0))
        if self.config.failure_rate and self._random.random() < self.config.failure_rate:
            raise make_error(self._random.choice(self.config.error_types))


def placeholder_for(model: type[BaseModel]) -> dict[str, Any]:
    """Build the simplest valid input for a pydantic model.

    Fields with defaults keep them; required fields get a value of the right
    type (first Literal option, "Fake <field>" for text, the minimum for
    numbers). Used when a test or demo didn't say what the answer should be.
    """
    values: dict[str, Any] = {}
    for name, info in model.model_fields.items():
        if not info.is_required():
            continue
        minimum = next((m.ge for m in info.metadata if hasattr(m, "ge")), None)
        values[name] = _placeholder_value(info.annotation, name, minimum)
    return values


def _placeholder_value(annotation: Any, name: str, minimum: Any) -> Any:
    origin = typing.get_origin(annotation)
    args = typing.get_args(annotation)
    if origin is Literal:
        return args[0]
    if origin in (typing.Union, types.UnionType):
        if type(None) in args:
            return None
        return _placeholder_value(args[0], name, minimum)
    if origin is list:
        return []
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return placeholder_for(annotation)
    if annotation is int:
        return minimum if minimum is not None else 0
    if annotation is float:
        return float(minimum) if minimum is not None else 0.5
    if annotation is bool:
        return False
    return f"Fake {name}"


_instance: FakeLLM | None = None


def get_fake_llm() -> FakeLLM:
    """The process-wide fake, configured from the environment on first use."""
    global _instance
    if _instance is None:
        _instance = FakeLLM(FakeLLMConfig.from_env())
        from app.config import settings

        if settings.demo_mode:
            from app.clients.demo_responses import install_demo_responses

            install_demo_responses(_instance)
    return _instance


def reset_fake_llm(config: FakeLLMConfig | None = None) -> FakeLLM:
    """Replace the process-wide fake (tests call this so state never leaks)."""
    global _instance
    _instance = FakeLLM(config or FakeLLMConfig())
    return _instance
