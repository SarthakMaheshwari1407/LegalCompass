"""Structured logs and Prometheus metrics."""

from __future__ import annotations

import json
import logging

import pytest
from prometheus_client import REGISTRY

from app.clients import ai_client
from app.clients.fake_llm import FakeLLMError
from app.observability import JsonFormatter, llm_outcome, reset_job_context, set_job_context
from app.worker.jobs import Job, StageOutcome
from app.worker.metrics import refresh_queue_metrics
from app.worker.runner import Worker
from tests.worker_support import FAST, all_jobs_finished, run_until


def metric(name: str, **labels) -> float:
    return REGISTRY.get_sample_value(name, labels) or 0.0


class Captured(logging.Handler):
    """Formats each record as it is emitted, like the real handler, so the
    job context of the moment is included."""

    def __init__(self):
        super().__init__()
        self.setFormatter(JsonFormatter())
        self.lines: list[dict] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(json.loads(self.format(record)))


@pytest.fixture
def captured():
    handler = Captured()
    root = logging.getLogger()
    root.addHandler(handler)
    previous = root.level
    root.setLevel(logging.INFO)
    yield handler
    root.removeHandler(handler)
    root.setLevel(previous)


# ---------------------------------------------------------------------------
# JSON logs
# ---------------------------------------------------------------------------


def test_log_lines_are_json_with_the_job_context(captured):
    token = set_job_context(job_id=7, submission_id="s-1", stage="redact", attempt=2, post_id=None)
    logging.getLogger("app.test").info("chunk %d done", 3, extra={"chunk": 3})
    reset_job_context(token)
    logging.getLogger("app.test").info("outside a job")

    inside, outside = captured.lines[-2:]
    assert inside["message"] == "chunk 3 done"
    assert inside["level"] == "info" and inside["logger"] == "app.test"
    assert (inside["job_id"], inside["submission_id"], inside["stage"], inside["attempt"]) == (7, "s-1", "redact", 2)
    assert inside["chunk"] == 3
    assert "post_id" not in inside  # None fields are left out
    assert "job_id" not in outside


def test_exceptions_are_included(captured):
    try:
        raise ValueError("bad chunk")
    except ValueError:
        logging.getLogger("app.test").exception("failed")

    assert "ValueError: bad chunk" in captured.lines[-1]["exception"]


# ---------------------------------------------------------------------------
# LLM call counter
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("error", "outcome"),
    [
        (None, "ok"),
        (TimeoutError(), "timeout"),
        (FakeLLMError(429, "busy"), "rate_limited"),
        (FakeLLMError(503, "down"), "server_error"),
        (FakeLLMError(400, "bad"), "client_error"),
        (RuntimeError("?"), "error"),
    ],
)
def test_llm_outcome_buckets(error, outcome):
    assert llm_outcome(error) == outcome


async def test_llm_calls_are_counted(fake_llm):
    ok_before = metric("llm_calls_total", outcome="ok")
    limited_before = metric("llm_calls_total", outcome="rate_limited")

    await ai_client.generate_text(system_prompt="s", user_prompt="u", max_output_tokens=1)
    fake_llm.fail_next("429")
    with pytest.raises(FakeLLMError):
        await ai_client.generate_text(system_prompt="s", user_prompt="u", max_output_tokens=1)

    assert metric("llm_calls_total", outcome="ok") == ok_before + 1
    assert metric("llm_calls_total", outcome="rate_limited") == limited_before + 1


async def test_streamed_calls_are_counted_once():
    before = metric("llm_calls_total", outcome="ok")

    async for _ in ai_client.stream_text(system_prompt="s", user_prompt="u", max_output_tokens=1):
        pass

    assert metric("llm_calls_total", outcome="ok") == before + 1


# ---------------------------------------------------------------------------
# Job metrics and the per-job log line (real worker, local Postgres)
# ---------------------------------------------------------------------------


@pytest.mark.db
async def test_each_job_is_counted_timed_and_logged(seed, pool, captured):
    [submission] = seed.submissions(1)
    calls = 0

    async def flaky(job: Job) -> StageOutcome:
        nonlocal calls
        calls += 1
        logging.getLogger("app.test").info("handler running")
        if calls == 1:
            raise FakeLLMError(429, "busy")
        return StageOutcome()

    retry_before = metric("jobs_processed_total", stage="extract", outcome="retry")
    ok_before = metric("jobs_processed_total", stage="extract", outcome="succeeded")
    timed_before = metric("job_duration_seconds_count", stage="extract")

    worker = Worker(pool, handlers={"extract": flaky}, config=FAST, worker_id="obs-test")
    await run_until([worker], all_jobs_finished(seed, [submission]))

    assert metric("jobs_processed_total", stage="extract", outcome="retry") == retry_before + 1
    assert metric("jobs_processed_total", stage="extract", outcome="succeeded") == ok_before + 1
    assert metric("job_duration_seconds_count", stage="extract") == timed_before + 2

    mine = [line for line in captured.lines if line.get("submission_id") == str(submission)]
    # The handler's own log line carries the job context too.
    assert any(line["message"] == "handler running" and line["stage"] == "extract" for line in mine)
    summaries = [line for line in mine if "outcome" in line]
    assert [(s["outcome"], s["attempt"]) for s in summaries] == [("retry", 1), ("succeeded", 2)]
    assert all(isinstance(s["duration_ms"], int) and s["worker_id"] == "obs-test" for s in summaries)


@pytest.mark.db
async def test_queue_gauges_follow_the_database(seed, pool):
    seed.submissions(3)  # three queued extract jobs, due now

    await refresh_queue_metrics(pool)

    assert metric("queue_depth", stage="extract") >= 3
    assert metric("queue_depth", stage="structure") == 0
    assert metric("oldest_queued_job_age_seconds") >= 0
