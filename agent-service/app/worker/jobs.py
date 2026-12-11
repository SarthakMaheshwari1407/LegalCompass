"""The job queue's SQL: claim, complete, fail, extend, release.

Two ideas hold this together:

  * A LEASE, not a lock, says who owns a job. Claiming sets locked_by and
    lease_until; a worker that stops renewing (crash, hang) loses the job
    when lease_until passes, and another worker may claim it.
  * Every later write is FENCED: it only applies `where id = ? and
    locked_by = ? and attempts = ? and status = 'running'`. `attempts` goes
    up on every claim, so it works as a fencing token: once someone else
    has reclaimed the job, the old owner's writes match 0 rows.

Together they give at-least-once processing: a job may be *executed* twice
(a slow worker and its replacement), but only one execution's result is
ever *committed*.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from psycopg import AsyncConnection
from psycopg_pool import AsyncConnectionPool

from app.worker.errors import backoff_seconds, describe, is_retryable

log = logging.getLogger(__name__)

Stage = Literal["extract", "redact", "structure", "embed_post", "retention_sweep"]
ResultWriter = Callable[[AsyncConnection], Awaitable[None]]


@dataclass(frozen=True)
class Job:
    id: int
    # None for embed_post jobs (they belong to a post) and the retention sweep
    submission_id: UUID | None
    post_id: UUID | None
    stage: Stage
    attempts: int
    max_attempts: int
    locked_by: str
    lease_until: datetime

    @property
    def fence(self) -> dict[str, Any]:
        return {"id": self.id, "worker_id": self.locked_by, "attempts": self.attempts}


@dataclass(frozen=True)
class StageOutcome:
    """What a stage handler returns when it succeeds.

    `write` runs inside the same transaction that marks the job finished, so
    a stage's result is saved if and only if this worker still owns the job.
    """

    write: ResultWriter | None = None
    next_stage: Stage | None = None
    # set by the structure stage once it has created the draft post
    post_id: UUID | None = None
    final_status: Literal["succeeded", "waiting_review"] = "succeeded"


# A stage handler: takes the claimed job, returns what to save (or raises).
Handler = Callable[[Job], Awaitable[StageOutcome]]


FENCE = (
    "id = %(id)s and locked_by = %(worker_id)s and attempts = %(attempts)s "
    "and status = 'running'"
)

CLAIM_SQL = """
update ingestion_jobs
set status = 'running',
    locked_by = %(worker_id)s,
    lease_until = now() + make_interval(secs => %(lease_seconds)s),
    attempts = attempts + 1
where id = (
    select id from ingestion_jobs
    where ((status = 'queued' and run_after <= now())
           or (status = 'running' and lease_until < now()))  -- owner crashed or hung
      and stage = any(%(stages)s::job_stage[])
    order by run_after, id
    limit 1
    for update skip locked
)
returning id, submission_id, post_id, stage::text as stage, attempts, max_attempts,
          locked_by, lease_until
"""


async def claim_job(
    pool: AsyncConnectionPool, worker_id: str, lease_seconds: float, stages: list[str]
) -> Job | None:
    """Take the next due job of one of `stages`, or None if there is nothing to do.

    One statement, so it is atomic on its own. SKIP LOCKED lets many workers
    run this at once: each skips rows another worker is in the middle of
    claiming instead of waiting for them. A worker only claims stages it has
    a handler for, so specialised workers (say, one only for embeddings) can
    share the queue.
    """
    async with pool.connection() as conn:
        cursor = await conn.execute(
            CLAIM_SQL,
            {"worker_id": worker_id, "lease_seconds": lease_seconds, "stages": stages},
        )
        row = await cursor.fetchone()
    return Job(**row) if row else None


class _LostLease(Exception):
    pass


async def complete_job(
    pool: AsyncConnectionPool,
    job: Job,
    *,
    result_writer: ResultWriter | None = None,
    next_stage: Stage | None = None,
    post_id: UUID | None = None,
    final_status: Literal["succeeded", "waiting_review"] = "succeeded",
) -> bool:
    """Save the stage's result, finish the job and enqueue the next stage — all
    in ONE transaction. Returns False (and saves nothing) if the lease was lost.
    """
    async with pool.connection() as conn:
        try:
            async with conn.transaction():
                if result_writer is not None:
                    await result_writer(conn)

                cursor = await conn.execute(
                    f"""update ingestion_jobs
                        set status = %(status)s::job_status, locked_by = null,
                            lease_until = null, last_error = null,
                            post_id = coalesce(%(post_id)s, post_id)
                        where {FENCE}""",
                    {**job.fence, "status": final_status, "post_id": post_id},
                )
                if cursor.rowcount == 0:
                    # Raising inside the transaction block rolls back the
                    # result_writer's changes too.
                    raise _LostLease

                if next_stage is not None:
                    await conn.execute(
                        """insert into ingestion_jobs (submission_id, post_id, stage)
                           values (%(submission_id)s, %(post_id)s, %(stage)s::job_stage)
                           on conflict (submission_id, stage) do nothing""",
                        {
                            "submission_id": job.submission_id,
                            "post_id": post_id or job.post_id,
                            "stage": next_stage,
                        },
                    )
        except _LostLease:
            log.warning("job %s (%s): lost lease, discarding result", job.id, job.stage)
            return False
    return True


# Stages whose failure means the upload has no usable redaction. Later stages
# leave the submission's verdict alone: if structure dies, the redaction is
# still cleared (and a requeued structure job needs it to be); if embed_post
# dies, only the post's vector is missing (Similar Cases falls back to
# lexical search). The job itself records the failure either way.
_STAGES_THAT_FAIL_THE_SUBMISSION = ("extract", "redact")


async def fail_job(
    pool: AsyncConnectionPool,
    job: Job,
    error: BaseException,
    *,
    backoff_base: float = 15.0,
    backoff_cap: float = 900.0,
) -> Literal["queued", "dead", "lost"]:
    """Schedule a retry, or give up. Returns the job's new status
    ("lost" if another worker owns it now, in which case nothing changed)."""
    message = describe(error)
    retry = is_retryable(error) and job.attempts < job.max_attempts

    async with pool.connection() as conn, conn.transaction():
        if retry:
            delay = backoff_seconds(job.attempts, base=backoff_base, cap=backoff_cap)
            cursor = await conn.execute(
                f"""update ingestion_jobs
                    set status = 'queued', locked_by = null, lease_until = null,
                        last_error = %(error)s,
                        run_after = now() + make_interval(secs => %(delay)s)
                    where {FENCE}""",
                {**job.fence, "error": message, "delay": delay},
            )
            if cursor.rowcount == 0:
                return "lost"
            log.info("job %s (%s) retry in %.1fs: %s", job.id, job.stage, delay, message)
            return "queued"

        cursor = await conn.execute(
            f"""update ingestion_jobs
                set status = 'dead', locked_by = null, lease_until = null,
                    last_error = %(error)s
                where {FENCE}""",
            {**job.fence, "error": message},
        )
        if cursor.rowcount == 0:
            return "lost"
        if job.stage in _STAGES_THAT_FAIL_THE_SUBMISSION:
            await conn.execute(
                """update raw_submissions
                   set redaction_status = 'failed', redaction_error = %(error)s
                   where id = %(submission_id)s""",
                {"error": f"{job.stage} failed: {message}", "submission_id": job.submission_id},
            )
        log.error("job %s (%s) is dead after %d attempt(s): %s",
                  job.id, job.stage, job.attempts, message)
        return "dead"


async def extend_lease(pool: AsyncConnectionPool, job: Job, lease_seconds: float) -> bool:
    """Heartbeat: push lease_until forward. False means the job is not ours any more."""
    async with pool.connection() as conn:
        cursor = await conn.execute(
            f"""update ingestion_jobs
                set lease_until = now() + make_interval(secs => %(lease_seconds)s)
                where {FENCE}""",
            {**job.fence, "lease_seconds": lease_seconds},
        )
    return cursor.rowcount == 1


async def release_job(pool: AsyncConnectionPool, job: Job) -> bool:
    """Hand a job back unfinished (graceful shutdown). The interrupted run
    doesn't count as an attempt, and the job is claimable again at once."""
    async with pool.connection() as conn:
        cursor = await conn.execute(
            f"""update ingestion_jobs
                set status = 'queued', locked_by = null, lease_until = null,
                    attempts = attempts - 1, run_after = now()
                where {FENCE}""",
            job.fence,
        )
    return cursor.rowcount == 1


async def ensure_retention_sweep(pool: AsyncConnectionPool) -> None:
    """Queue a retention sweep unless one is already waiting or running.

    Each sweep queues the next one when it finishes; this covers a fresh
    database, or a sweep that died. Safe to call from every worker at startup.
    """
    async with pool.connection() as conn:
        await conn.execute(
            """insert into ingestion_jobs (stage)
               select 'retention_sweep'
               where not exists (
                   select 1 from ingestion_jobs
                   where stage = 'retention_sweep' and status in ('queued', 'running'))
               on conflict do nothing"""
        )
