"""Queue gauges for Prometheus: how much is waiting, and for how long.

The counters and histogram are updated as jobs finish (runner.py). Queue
depth can't be counted that way (other workers and the web app add jobs), so
it is sampled from the database on a timer. Every worker process samples the
same table; in Grafana use max() across workers, not sum().
"""

from __future__ import annotations

import asyncio
import contextlib
import logging

from psycopg_pool import AsyncConnectionPool

from app.observability import OLDEST_QUEUED_AGE, QUEUE_DEPTH

log = logging.getLogger(__name__)

STAGES = ("extract", "redact", "structure", "embed_post", "retention_sweep")

SNAPSHOT_SQL = """
select stage::text as stage,
       count(*) filter (where status = 'queued') as queued,
       coalesce(extract(epoch from now() - min(run_after)
                filter (where status = 'queued' and run_after <= now())), 0) as oldest_due
from ingestion_jobs
group by stage
"""


async def refresh_queue_metrics(pool: AsyncConnectionPool) -> None:
    async with pool.connection() as conn:
        rows = await (await conn.execute(SNAPSHOT_SQL)).fetchall()
    by_stage = {row["stage"]: row for row in rows}
    for stage in STAGES:  # stages with no rows report 0, not a stale value
        QUEUE_DEPTH.labels(stage=stage).set(by_stage[stage]["queued"] if stage in by_stage else 0)
    OLDEST_QUEUED_AGE.set(max((float(row["oldest_due"]) for row in rows), default=0.0))


async def sample_queue_forever(pool: AsyncConnectionPool, interval_seconds: float = 15) -> None:
    while True:
        try:
            await refresh_queue_metrics(pool)
        except Exception:  # noqa: BLE001 - a missed sample isn't worth crashing for
            log.exception("queue metrics sample failed")
        await asyncio.sleep(interval_seconds)


@contextlib.asynccontextmanager
async def queue_sampler(pool: AsyncConnectionPool, interval_seconds: float = 15):
    task = asyncio.create_task(sample_queue_forever(pool, interval_seconds))
    try:
        yield
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
