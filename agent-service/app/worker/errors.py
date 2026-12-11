"""Which failures are worth retrying, and how long to wait before retrying.

Retryable means "the same input might work later": the provider was busy
(429), had an outage (5xx), timed out, or the network dropped. Permanent
means retrying would fail the same way every time: a file we can't read, a
model answer that doesn't fit the schema, or a 400 (we sent a bad request).
"""

from __future__ import annotations

import random

import psycopg
from pydantic import ValidationError

from app.services.file_extraction import ExtractionError


class PermanentJobError(Exception):
    """Raise from a stage handler when retrying cannot help."""


PERMANENT_TYPES: tuple[type[BaseException], ...] = (
    PermanentJobError,
    ExtractionError,
    ValidationError,
)
RETRYABLE_TYPES: tuple[type[BaseException], ...] = (
    TimeoutError,  # also asyncio.TimeoutError on Python 3.11+
    ConnectionError,
    psycopg.OperationalError,
)


def _status_code(error: BaseException) -> int | None:
    """HTTP status from provider errors: google-genai's APIError and FakeLLMError
    use `.code`, many HTTP clients use `.status_code`."""
    for attribute in ("code", "status_code"):
        value = getattr(error, attribute, None)
        if isinstance(value, int):
            return value
    return None


def is_retryable(error: BaseException) -> bool:
    if isinstance(error, PERMANENT_TYPES):
        return False
    if isinstance(error, RETRYABLE_TYPES):
        return True
    status = _status_code(error)
    if status is not None:
        return status == 429 or status >= 500
    # Unknown errors get retried: a bug would fail every attempt and end up
    # dead after max_attempts anyway, but a transient glitch we didn't
    # anticipate gets another chance.
    return True


def backoff_seconds(
    attempts: int,
    *,
    base: float = 15.0,
    cap: float = 900.0,
    rng: random.Random | None = None,
) -> float:
    """Exponential backoff with jitter: min(base * 2^attempts, cap) * U(0.5, 1.5).

    The jitter spreads retries out: without it, every job that failed during
    the same provider outage would retry at the same instant and cause the
    next outage (the "thundering herd").
    """
    delay = min(base * (2**attempts), cap)
    return delay * (rng or random).uniform(0.5, 1.5)


def describe(error: BaseException) -> str:
    """The message stored in ingestion_jobs.last_error.

    Short, and only the exception's own message — never the document text the
    handler was working on.
    """
    message = str(error).strip() or "no message"
    return f"{type(error).__name__}: {message}"[:500]
