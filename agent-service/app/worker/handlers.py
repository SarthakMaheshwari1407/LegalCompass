"""Stage handlers: what the worker does for each kind of job.

A handler receives the claimed Job and returns a StageOutcome (the result to
save, plus the next stage), or raises. It should not write to the database
itself: anything it wants saved goes in `StageOutcome.write`, which runs in
the fenced transaction that finishes the job.

These are stubs for now. Step 8 replaces them with the real extract, redact,
structure and embed logic.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable

from app.worker.jobs import Job, Stage, StageOutcome

log = logging.getLogger(__name__)

Handler = Callable[[Job], Awaitable[StageOutcome]]

NEXT_STAGE: dict[Stage, Stage | None] = {
    "extract": "redact",
    "redact": "structure",
    "structure": "embed_post",
    "embed_post": None,
}


async def _stub(job: Job) -> StageOutcome:
    log.info("job %s: %s stage is a stub, passing it through", job.id, job.stage)
    return StageOutcome(next_stage=NEXT_STAGE[job.stage])


HANDLERS: dict[Stage, Handler] = {stage: _stub for stage in NEXT_STAGE}
STUB_STAGES = frozenset(stage for stage, handler in HANDLERS.items() if handler is _stub)
