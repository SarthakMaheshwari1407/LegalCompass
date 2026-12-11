"""The worker loop: N slots, each claiming and running one job at a time.

Per job:
  claim → run the stage handler, with a heartbeat renewing the lease
        → success: complete_job (fenced)   failure: fail_job (retry or dead)

If the heartbeat finds the lease gone, someone else owns the job now, so the
handler is cancelled: its result could never be saved anyway.

Shutdown (SIGTERM/SIGINT → stop()): slots stop claiming, running jobs get
`shutdown_grace_seconds` to finish, and any still running after that are
cancelled and released back to the queue.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import socket
import time
import uuid
from dataclasses import dataclass

from psycopg_pool import AsyncConnectionPool

from app.config import settings
from app.observability import (
    JOB_DURATION,
    JOBS_PROCESSED,
    reset_job_context,
    set_job_context,
)
from app.worker.errors import PermanentJobError
from app.worker.jobs import (
    Handler,
    Job,
    Stage,
    claim_job,
    complete_job,
    extend_lease,
    fail_job,
    release_job,
)

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class WorkerConfig:
    concurrency: int = 4
    lease_seconds: float = 180.0
    # None turns the heartbeat off (tests use it to create a "zombie" worker)
    heartbeat_seconds: float | None = 60.0
    poll_seconds: float = 1.0
    shutdown_grace_seconds: float = 30.0
    backoff_base_seconds: float = 15.0
    backoff_cap_seconds: float = 900.0

    @classmethod
    def from_settings(cls) -> WorkerConfig:
        return cls(
            concurrency=settings.worker_concurrency,
            lease_seconds=settings.worker_lease_seconds,
            heartbeat_seconds=settings.worker_heartbeat_seconds,
            poll_seconds=settings.worker_poll_seconds,
            shutdown_grace_seconds=settings.worker_shutdown_grace_seconds,
        )


def default_worker_id() -> str:
    return f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:6]}"


class Worker:
    def __init__(
        self,
        pool: AsyncConnectionPool,
        *,
        handlers: dict[Stage, Handler],
        config: WorkerConfig | None = None,
        worker_id: str | None = None,
    ):
        self.pool = pool
        self.handlers = handlers
        self.config = config or WorkerConfig()
        self.worker_id = worker_id or default_worker_id()
        self._stopping = asyncio.Event()

    def stop(self) -> None:
        """Stop claiming new jobs; run() returns once current jobs are done."""
        if not self._stopping.is_set():
            log.info("worker %s: stopping", self.worker_id)
        self._stopping.set()

    async def run(self) -> None:
        log.info("worker %s: starting %d slot(s)", self.worker_id, self.config.concurrency)
        await asyncio.gather(*(self._slot() for _ in range(self.config.concurrency)))
        log.info("worker %s: stopped", self.worker_id)

    # ----- one slot ------------------------------------------------------

    async def _slot(self) -> None:
        while not self._stopping.is_set():
            try:
                job = await claim_job(
                    self.pool, self.worker_id, self.config.lease_seconds, list(self.handlers)
                )
            except Exception:  # noqa: BLE001 - the database may be briefly away
                log.exception("worker %s: claim failed", self.worker_id)
                await self._idle()
                continue

            if job is None:
                await self._idle()
                continue

            try:
                await self.run_job(job)
            except Exception:  # noqa: BLE001
                # complete/fail could not reach the database. The job keeps its
                # lease, which expires, and then another claim retries it.
                log.exception("worker %s: job %s could not be recorded", self.worker_id, job.id)

    async def _idle(self) -> None:
        """Sleep for poll_seconds, but wake at once if we are told to stop."""
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self._stopping.wait(), timeout=self.config.poll_seconds)

    # ----- one job -------------------------------------------------------

    async def run_job(self, job: Job) -> str:
        """Run one claimed job and record what happened. Returns the outcome:
        succeeded, waiting_review, retry, dead, lost_lease or released."""
        # Every log line from here on, including from the handler's tasks
        # (created below, so they copy this context), carries these fields.
        token = set_job_context(
            job_id=job.id,
            submission_id=str(job.submission_id) if job.submission_id else None,
            post_id=str(job.post_id) if job.post_id else None,
            stage=job.stage,
            attempt=job.attempts,
            worker_id=self.worker_id,
        )
        started = time.perf_counter()
        outcome = "error"  # recording the outcome itself failed (e.g. database down)
        try:
            outcome = await self._run(job)
            return outcome
        finally:
            seconds = time.perf_counter() - started
            JOBS_PROCESSED.labels(stage=job.stage, outcome=outcome).inc()
            JOB_DURATION.labels(stage=job.stage).observe(seconds)
            log.info(
                "job %s finished: %s",
                job.id,
                outcome,
                extra={"outcome": outcome, "duration_ms": round(seconds * 1000)},
            )
            reset_job_context(token)

    async def _run(self, job: Job) -> str:
        if job.attempts > job.max_attempts:
            # Only reachable when leases kept expiring (the worker crashed or
            # hung on every attempt), so no failure was ever recorded.
            return await self._fail(job, PermanentJobError("lease expired on every attempt"))

        work = asyncio.create_task(self.handlers[job.stage](job))
        lease_lost = asyncio.Event()
        heartbeat = (
            asyncio.create_task(self._heartbeat(job, work, lease_lost))
            if self.config.heartbeat_seconds
            else None
        )
        stopping = asyncio.create_task(self._stopping.wait())
        try:
            await asyncio.wait({work, stopping}, return_when=asyncio.FIRST_COMPLETED)
            if not work.done():
                # Shutting down mid-job: give it a little time to finish.
                await asyncio.wait({work}, timeout=self.config.shutdown_grace_seconds)
            if not work.done():
                return await self._release(job, work)
            return await self._settle(job, work, lease_lost)
        finally:
            stopping.cancel()
            if heartbeat is not None:
                heartbeat.cancel()

    async def _settle(self, job: Job, work: asyncio.Task, lease_lost: asyncio.Event) -> str:
        """Record a finished handler: complete, fail, or (lease lost) nothing."""
        if work.cancelled():
            if lease_lost.is_set():
                log.warning("job %s: lease lost mid-run, handler cancelled", job.id)
            return "lost_lease"

        error = work.exception()
        if error is not None:
            return await self._fail(job, error)

        outcome = work.result()
        saved = await complete_job(
            self.pool,
            job,
            result_writer=outcome.write,
            next_stage=outcome.next_stage,
            post_id=outcome.post_id,
            final_status=outcome.final_status,
        )
        return outcome.final_status if saved else "lost_lease"

    async def _release(self, job: Job, work: asyncio.Task) -> str:
        work.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await work
        released = await release_job(self.pool, job)
        log.info("job %s: released on shutdown (%s)", job.id, "ok" if released else "lease already lost")
        return "released" if released else "lost_lease"

    async def _fail(self, job: Job, error: BaseException) -> str:
        status = await fail_job(
            self.pool,
            job,
            error,
            backoff_base=self.config.backoff_base_seconds,
            backoff_cap=self.config.backoff_cap_seconds,
        )
        return {"queued": "retry", "dead": "dead", "lost": "lost_lease"}[status]

    async def _heartbeat(self, job: Job, work: asyncio.Task, lease_lost: asyncio.Event) -> None:
        assert self.config.heartbeat_seconds
        while True:
            await asyncio.sleep(self.config.heartbeat_seconds)
            try:
                still_ours = await extend_lease(self.pool, job, self.config.lease_seconds)
            except Exception:  # noqa: BLE001
                # A missed beat is fine: the lease has room for a few.
                log.exception("job %s: heartbeat failed", job.id)
                continue
            if not still_ours:
                lease_lost.set()
                work.cancel()
                return
