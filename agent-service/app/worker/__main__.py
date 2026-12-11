"""Entry point: `python -m app.worker` (from the agent-service directory)."""

from __future__ import annotations

import asyncio
import logging
import signal
import sys

from app.config import settings
from app.services.envelope import EnvelopeError, encrypt_text
from app.worker.db import create_pool
from app.worker.jobs import ensure_retention_sweep
from app.worker.pipeline import Pipeline
from app.worker.runner import Worker, WorkerConfig

log = logging.getLogger("app.worker")


def _install_signal_handlers(worker: Worker) -> None:
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, worker.stop)
        except NotImplementedError:
            # Windows event loops don't support add_signal_handler; a plain
            # handler that schedules stop() on the loop does the same job.
            signal.signal(sig, lambda *_: loop.call_soon_threadsafe(worker.stop))


async def _run(database_url: str) -> None:
    config = WorkerConfig.from_settings()
    # Each slot uses one connection at a time, plus one for its heartbeat.
    async with create_pool(database_url, max_size=config.concurrency * 2) as pool:
        await ensure_retention_sweep(pool)
        worker = Worker(pool, handlers=Pipeline(pool).handlers(), config=config)
        _install_signal_handlers(worker)
        await worker.run()


def main() -> int:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    if not settings.database_url:
        log.error("DATABASE_URL is not set. Add it to agent-service/.env (see .env.example).")
        return 1
    try:
        encrypt_text("startup check", "startup")  # fail now, not on the first upload
    except EnvelopeError as exc:
        log.error("%s See agent-service/.env.example.", exc)
        return 1
    if sys.platform == "win32":
        # psycopg's async mode can't use Windows' default Proactor event loop.
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(_run(settings.database_url))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
