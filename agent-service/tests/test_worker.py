"""The ingestion worker against a real Postgres.

Unit tests first (error classification, backoff), then correctness tests that
run real workers on the local Supabase database with fake stage handlers:
concurrency, crash recovery, zombie workers, retries, heartbeat and
shutdown.

Database helpers (Seed, run_until, …) are in tests/worker_support.py; the
`seed` and `pool` fixtures are in conftest.py.
"""

from __future__ import annotations

import asyncio
import logging
import random
from collections import Counter

import psycopg
import pytest
from pydantic import BaseModel

from app.clients.fake_llm import FakeLLMError
from app.services.file_extraction import ExtractionError
from app.worker.errors import PermanentJobError, backoff_seconds, describe, is_retryable
from app.worker.jobs import Job, StageOutcome, claim_job, complete_job
from app.worker.runner import Worker, WorkerConfig
from tests.worker_support import FAST, all_jobs_finished, run_until, write_result

# ---------------------------------------------------------------------------
# Unit tests: no database
# ---------------------------------------------------------------------------


class _Strict(BaseModel):
    count: int


def _validation_error() -> Exception:
    try:
        _Strict.model_validate({"count": "many"})
    except Exception as exc:  # noqa: BLE001
        return exc
    raise AssertionError("expected a validation error")


@pytest.mark.parametrize(
    ("error", "retryable"),
    [
        (TimeoutError("slow"), True),
        (asyncio.TimeoutError(), True),
        (ConnectionError("reset"), True),
        (psycopg.OperationalError("server closed the connection"), True),
        (FakeLLMError(429, "busy"), True),
        (FakeLLMError(500, "oops"), True),
        (FakeLLMError(503, "down"), True),
        (FakeLLMError(400, "bad request"), False),
        (FakeLLMError(404, "no such model"), False),
        (ExtractionError("not a document"), False),
        (PermanentJobError("give up"), False),
        (_validation_error(), False),
        (RuntimeError("something unexpected"), True),
    ],
    ids=lambda value: type(value).__name__ if isinstance(value, Exception) else str(value),
)
def test_error_classification(error, retryable):
    assert is_retryable(error) is retryable


def test_backoff_doubles_with_jitter_and_is_capped():
    rng = random.Random(1)
    for attempts in range(1, 10):
        expected = min(15 * 2**attempts, 900)
        delay = backoff_seconds(attempts, rng=rng)
        assert 0.5 * expected <= delay <= 1.5 * expected

    assert backoff_seconds(30, rng=rng) <= 900 * 1.5


def test_backoff_jitter_spreads_retries_out():
    delays = {round(backoff_seconds(3), 3) for _ in range(50)}

    assert len(delays) > 40  # not all at the same instant


def test_error_description_is_short_and_typed():
    message = describe(FakeLLMError(429, "x" * 2000))

    assert message.startswith("FakeLLMError: 429")
    assert len(message) <= 500


# ---------------------------------------------------------------------------
# Correctness tests
# ---------------------------------------------------------------------------

@pytest.mark.db
async def test_200_jobs_8_workers_each_succeeds_exactly_once(seed, pool):
    submissions = seed.submissions(200)
    executions: Counter[int] = Counter()

    async def handler(job: Job) -> StageOutcome:
        executions[job.id] += 1
        await asyncio.sleep(random.uniform(0, 0.005))
        return StageOutcome(write=write_result(job.submission_id, "x"))

    workers = [
        Worker(pool, handlers={"extract": handler}, config=FAST, worker_id=f"w{i}")
        for i in range(8)
    ]
    await run_until(workers, all_jobs_finished(seed, submissions), timeout=60)

    statuses = seed.conn.execute(
        """select j.status::text, j.attempts, rs.redacted_text, count(*)
           from ingestion_jobs j join raw_submissions rs on rs.id = j.submission_id
           where j.submission_id = any(%s)
           group by 1, 2, 3""",
        [submissions],
    ).fetchall()
    assert statuses == [("succeeded", 1, "x", 200)]  # every result saved exactly once
    assert len(executions) == 200 and set(executions.values()) == {1}  # and run once


@pytest.mark.db
async def test_crashed_workers_job_is_reclaimed_after_its_lease(seed, pool):
    [submission] = seed.submissions(1)
    # "Worker A" claims with a short lease and then dies: it never completes.
    crashed = await claim_job(pool, "worker-a", lease_seconds=0.3, stages=["extract"])
    assert crashed is not None and crashed.submission_id == submission

    async def handler(job: Job) -> StageOutcome:
        return StageOutcome(write=write_result(job.submission_id, "B"))

    worker_b = Worker(pool, handlers={"extract": handler}, config=FAST, worker_id="worker-b")
    await run_until([worker_b], all_jobs_finished(seed, [submission]))

    job = seed.job(submission)
    assert (job["status"], job["attempts"]) == ("succeeded", 2)
    assert seed.result(submission) == "B"
    # If worker A comes back to life, its result is refused.
    assert await complete_job(pool, crashed, result_writer=write_result(submission, "A")) is False
    assert seed.result(submission) == "B"


@pytest.mark.db
async def test_zombie_workers_late_result_is_discarded(seed, pool, caplog):
    [submission] = seed.submissions(1)
    a_started, a_finished = asyncio.Event(), asyncio.Event()

    async def slow_handler(job: Job) -> StageOutcome:
        a_started.set()
        await asyncio.sleep(1.0)  # far past its 0.3s lease, and no heartbeat
        a_finished.set()
        return StageOutcome(write=write_result(job.submission_id, "A"))

    async def b_handler(job: Job) -> StageOutcome:
        # Still running when A tries to finish, so A is refused by the fence
        # (locked_by/attempts), not merely because the job already succeeded.
        await a_finished.wait()
        await asyncio.sleep(0.2)
        return StageOutcome(write=write_result(job.submission_id, "B"))

    zombie_config = WorkerConfig(**{**FAST.__dict__, "lease_seconds": 0.3})
    worker_a = Worker(pool, handlers={"extract": slow_handler}, config=zombie_config, worker_id="A")
    worker_b = Worker(pool, handlers={"extract": b_handler}, config=FAST, worker_id="B")

    caplog.set_level(logging.WARNING, logger="app.worker.jobs")
    task_a = asyncio.create_task(worker_a.run())
    await a_started.wait()
    # B starts once A holds the job; it takes over when A's lease runs out.
    await run_until([worker_b], all_jobs_finished(seed, [submission]))
    worker_a.stop()
    await task_a

    job = seed.job(submission)
    assert (job["status"], job["attempts"]) == ("succeeded", 2)
    assert seed.result(submission) == "B"  # A's write was rolled back
    assert "lost lease, discarding result" in caplog.text


@pytest.mark.db
async def test_heartbeat_keeps_a_long_job_from_being_taken(seed, pool):
    [submission] = seed.submissions(1)
    started = asyncio.Event()

    async def long_handler(job: Job) -> StageOutcome:
        started.set()
        await asyncio.sleep(1.5)  # 2.5x the lease, kept alive by the heartbeat
        return StageOutcome(write=write_result(job.submission_id, "A"))

    async def thief_handler(job: Job) -> StageOutcome:
        return StageOutcome(write=write_result(job.submission_id, "THIEF"))

    # Lease = 6 heartbeats, so one slow beat can't let the lease run out.
    beating = WorkerConfig(**{**FAST.__dict__, "lease_seconds": 0.6, "heartbeat_seconds": 0.1})
    owner = Worker(pool, handlers={"extract": long_handler}, config=beating, worker_id="owner")
    thief = Worker(pool, handlers={"extract": thief_handler}, config=FAST, worker_id="thief")

    owner_task = asyncio.create_task(owner.run())
    await started.wait()
    await run_until([thief], all_jobs_finished(seed, [submission]))
    owner.stop()
    await owner_task

    job = seed.job(submission)
    assert (job["status"], job["attempts"]) == ("succeeded", 1)
    assert seed.result(submission) == "A"


@pytest.mark.db
async def test_heartbeat_cancels_the_handler_when_the_lease_is_lost(seed, pool):
    [submission] = seed.submissions(1)
    started, cancelled = asyncio.Event(), asyncio.Event()

    async def handler(job: Job) -> StageOutcome:
        started.set()
        try:
            await asyncio.sleep(10)
        except asyncio.CancelledError:
            cancelled.set()
            raise
        return StageOutcome()

    beating = WorkerConfig(**{**FAST.__dict__, "heartbeat_seconds": 0.05})
    worker = Worker(pool, handlers={"extract": handler}, config=beating, worker_id="victim")
    task = asyncio.create_task(worker.run())
    await started.wait()

    # Someone else reclaims the job (what a reaper does after a lease expires).
    seed.conn.execute(
        """update ingestion_jobs set locked_by = 'someone-else', attempts = attempts + 1
           where submission_id = %s""",
        [submission],
    )
    async with asyncio.timeout(5):
        await cancelled.wait()
    worker.stop()
    await task

    assert seed.job(submission)["locked_by"] == "someone-else"  # untouched by the victim


@pytest.mark.db
async def test_429_twice_then_success(seed, pool):
    [submission] = seed.submissions(1)
    calls = 0

    async def flaky(job: Job) -> StageOutcome:
        nonlocal calls
        calls += 1
        if calls <= 2:
            raise FakeLLMError(429, "rate limited")
        return StageOutcome(write=write_result(job.submission_id, "ok"))

    worker = Worker(pool, handlers={"extract": flaky}, config=FAST)
    await run_until([worker], all_jobs_finished(seed, [submission]))

    job = seed.job(submission)
    assert (job["status"], job["attempts"], job["last_error"]) == ("succeeded", 3, None)
    assert seed.result(submission) == "ok"


@pytest.mark.db
@pytest.mark.parametrize(
    "error", [PermanentJobError("unreadable"), FakeLLMError(400, "bad request")]
)
async def test_permanent_error_is_dead_after_one_attempt(seed, pool, error):
    [submission] = seed.submissions(1)

    async def broken(job: Job) -> StageOutcome:
        raise error

    worker = Worker(pool, handlers={"extract": broken}, config=FAST)
    await run_until([worker], all_jobs_finished(seed, [submission]))

    job = seed.job(submission)
    assert (job["status"], job["attempts"]) == ("dead", 1)
    assert type(error).__name__ in job["last_error"]
    status, message = seed.conn.execute(
        "select redaction_status::text, redaction_error from raw_submissions where id = %s",
        [submission],
    ).fetchone()
    assert status == "failed" and message.startswith("extract failed")


@pytest.mark.db
async def test_retryable_error_is_dead_after_max_attempts(seed, pool):
    [submission] = seed.submissions(1)
    seed.conn.execute(
        "update ingestion_jobs set max_attempts = 3 where submission_id = %s", [submission]
    )

    async def always_busy(job: Job) -> StageOutcome:
        raise FakeLLMError(503, "overloaded")

    worker = Worker(pool, handlers={"extract": always_busy}, config=FAST)
    await run_until([worker], all_jobs_finished(seed, [submission]))

    job = seed.job(submission)
    assert (job["status"], job["attempts"]) == ("dead", 3)
    assert "503" in job["last_error"]


@pytest.mark.db
async def test_shutdown_releases_an_unfinished_job(seed, pool):
    [submission] = seed.submissions(1)
    started = asyncio.Event()

    async def endless(job: Job) -> StageOutcome:
        started.set()
        await asyncio.sleep(60)
        return StageOutcome()

    worker = Worker(pool, handlers={"extract": endless}, config=FAST)
    task = asyncio.create_task(worker.run())
    await started.wait()
    worker.stop()
    async with asyncio.timeout(5):
        await task

    job = seed.job(submission)
    # Back in the queue, claimable at once, and the interrupted run isn't counted.
    assert (job["status"], job["attempts"], job["locked_by"]) == ("queued", 0, None)
