"""Entry point: `python -m app.worker` (from the agent-service directory)."""

from __future__ import annotations

import asyncio
import logging
import signal
import sys

from app.config import settings
from app.worker.db import create_pool
from app.worker.handlers import STUB_STAGES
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
        worker = Worker(pool, config=config)
        _install_signal_handlers(worker)
        await worker.run()


def main() -> int:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    if not settings.database_url:
        log.error("DATABASE_URL is not set. Add it to agent-service/.env (see .env.example).")
        return 1
    if STUB_STAGES:
        log.warning(
            "stages %s are stubs: they pass jobs through without doing the work",
            ", ".join(sorted(STUB_STAGES)),
        )
    if sys.platform == "win32":
        # psycopg's async mode can't use Windows' default Proactor event loop.
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    asyncio.run(_run(settings.database_url))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
