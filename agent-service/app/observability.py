"""Structured logs and Prometheus metrics.

Logs: one JSON object per line. Inside a job, every log line, including
lines logged deep in the pipeline or the AI client, automatically carries
job_id, submission_id, stage and attempt. The worker sets them once, in a
context variable, and asyncio copies that context into every task the job
starts.

Metrics: Prometheus counters, a histogram and gauges, served on the
worker's /metrics endpoint (see app/worker/__main__.py) and scraped by the
local Prometheus in docker-compose.yml. The names are listed in
docs/OBSERVABILITY.md.
"""

from __future__ import annotations

import contextvars
import json
import logging
from datetime import UTC, datetime
from typing import Any

from prometheus_client import Counter, Gauge, Histogram

# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------

JOBS_PROCESSED = Counter(
    "jobs_processed_total",
    "Ingestion jobs the worker finished handling, by stage and outcome.",
    # succeeded, waiting_review, retry, dead, lost_lease, released, or error
    # (the outcome couldn't be recorded; the lease expires and the job reruns)
    ["stage", "outcome"],
)
JOB_DURATION = Histogram(
    "job_duration_seconds",
    "Time from claiming a job to recording its outcome.",
    ["stage"],
    # LLM-bound stages take seconds to minutes; extraction is sub-second.
    buckets=(0.1, 0.5, 1, 2, 5, 10, 20, 30, 60, 120, 300, 600),
)
QUEUE_DEPTH = Gauge(
    "queue_depth",
    "Jobs waiting in the queue (status queued), by stage.",
    ["stage"],
)
OLDEST_QUEUED_AGE = Gauge(
    "oldest_queued_job_age_seconds",
    "How long the longest-waiting due job has been due (from run_after).",
)
LLM_CALLS = Counter(
    "llm_calls_total",
    "Calls to the language model, by outcome.",
    ["outcome"],  # ok, rate_limited, server_error, client_error, timeout, error
)


LLM_TOKENS = Counter(
    "llm_tokens_total",
    "Tokens sent to and received from the model.",
    ["direction"],  # input, output
)
LLM_COST = Counter(
    "llm_estimated_cost_usd_total",
    "Estimated model cost in USD, from the configured per-token prices.",
)
BREAKER_STATE = Gauge(
    "llm_circuit_breaker_state",
    "Circuit breaker per model: 0 closed, 1 half-open, 2 open.",
    ["model"],
)
LIBRARY_CACHE = Counter(
    "library_answer_cache_total",
    "Ask-the-library semantic cache lookups.",
    ["result"],  # hit, miss
)


def llm_outcome(error: BaseException | None) -> str:
    """Bucket a model call's result for llm_calls_total."""
    if error is None:
        return "ok"
    if isinstance(error, TimeoutError):
        return "timeout"
    if type(error).__name__ == "AIUnavailable":
        return "circuit_open"
    code = getattr(error, "code", None) or getattr(error, "status_code", None)
    if code == 429:
        return "rate_limited"
    if isinstance(code, int) and code >= 500:
        return "server_error"
    if isinstance(code, int) and 400 <= code < 500:
        return "client_error"
    return "error"


# ---------------------------------------------------------------------------
# Structured logs
# ---------------------------------------------------------------------------

_job_context: contextvars.ContextVar[dict[str, Any] | None] = contextvars.ContextVar(
    "job_context", default=None
)


def set_job_context(**fields: Any) -> contextvars.Token:
    """Attach fields to every log line until reset_job_context(token)."""
    return _job_context.set({k: v for k, v in fields.items() if v is not None})


def reset_job_context(token: contextvars.Token) -> None:
    _job_context.reset(token)


# Attributes every LogRecord has; anything else was passed via `extra=`.
_STANDARD = set(vars(logging.LogRecord("", 0, "", 0, "", None, None))) | {"message", "asctime"}


class JsonFormatter(logging.Formatter):
    """One JSON object per line: easy to search, filter and ship to a log store."""

    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname.lower(),
            "logger": record.name,
            "message": record.getMessage(),
        }
        entry.update(_job_context.get() or {})
        entry.update({k: v for k, v in vars(record).items() if k not in _STANDARD})
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, default=str)


def configure_logging(fmt: str = "json", level: int = logging.INFO) -> None:
    handler = logging.StreamHandler()
    if fmt == "json":
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
    # The HTTP clients log every request at INFO; that's noise next to job logs.
    for noisy in ("httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
