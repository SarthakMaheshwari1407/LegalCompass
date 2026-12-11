"""The real ingestion stages: extract → redact → structure, and embed_post.

Each handler reads what it needs, does the slow work (download, LLM calls),
and returns a StageOutcome whose `write` saves the result. The worker runs
that write inside the fenced transaction that finishes the job, so a stage's
result is saved only if this worker still owns the job.

One deliberate exception: the redact stage checkpoints each chunk as soon as
it is redacted (table redaction_chunks), outside that transaction. That is
what lets a retry skip the chunks already done, and it is safe because a
checkpoint is a cache: a worker that has lost its lease writing an equally
valid redaction of the same chunk changes nothing that matters.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from psycopg import AsyncConnection
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool

from app.clients.embeddings_client import embed_text
from app.clients.supabase_client import get_supabase_admin_client
from app.config import settings
from app.schemas.response_schemas import RedactionChunkResult
from app.services import usage
from app.services.embeddings import build_embedding_source
from app.services.envelope import decrypt_text, encrypt_text, is_encrypted
from app.services.file_extraction import extract_text
from app.services.redaction import chunk_text, redact_chunk_hybrid, summarise
from app.services.structuring import structure_insight
from app.worker.errors import PermanentJobError
from app.worker.jobs import Handler, Job, Stage, StageOutcome

log = logging.getLogger(__name__)

Downloader = Callable[[str], Awaitable[bytes]]
Remover = Callable[[list[str]], Awaitable[None]]
Embedder = Callable[[str], Awaitable[list[float]]]


async def download_from_storage(storage_path: str) -> bytes:
    """The raw upload, from the private bucket (service-role client)."""
    bucket = get_supabase_admin_client().storage.from_(settings.storage_bucket)
    return await asyncio.to_thread(bucket.download, storage_path)


async def remove_from_storage(storage_paths: list[str]) -> None:
    """Delete raw uploads. Removing a file that is already gone is not an error,
    so a retried sweep can safely remove the same paths again."""
    bucket = get_supabase_admin_client().storage.from_(settings.storage_bucket)
    await asyncio.to_thread(bucket.remove, storage_paths)


# Submissions purged per sweep; a full batch makes the next sweep run at once.
RETENTION_BATCH = 100


async def embed_document(text: str) -> list[float]:
    if not settings.embeddings_enabled:
        raise PermanentJobError("No embedding provider is configured (GEMINI_API_KEY is not set).")
    return await embed_text(text, "document")


def chunk_hash(chunk: str) -> str:
    return hashlib.sha256(chunk.encode("utf-8")).hexdigest()


def vector_literal(vector: list[float]) -> str:
    """pgvector's text format, e.g. '[0.1,0.2]', cast with ::vector in SQL."""
    return "[" + ",".join(repr(float(v)) for v in vector) + "]"


class Pipeline:
    def __init__(
        self,
        pool: AsyncConnectionPool,
        *,
        download: Downloader = download_from_storage,
        remove: Remover = remove_from_storage,
        embed: Embedder = embed_document,
    ):
        self.pool = pool
        self.download = download
        self.remove = remove
        self.embed = embed

    def handlers(self) -> dict[Stage, Handler]:
        return {
            "extract": self.extract,
            "redact": self.redact,
            "structure": self.structure,
            "embed_post": self.embed_post,
            "retention_sweep": self.retention_sweep,
        }

    # ----- helpers -------------------------------------------------------

    async def _one(self, sql: str, params: list[Any]) -> dict | None:
        async with self.pool.connection() as conn:
            cursor = await conn.execute(sql, params)
            return await cursor.fetchone()

    async def _all(self, sql: str, params: list[Any]) -> list[dict]:
        async with self.pool.connection() as conn:
            cursor = await conn.execute(sql, params)
            return await cursor.fetchall()

    async def _charge_to(self, job: Job, org_id) -> None:
        """Attribute this stage's model calls to the org, and refuse to spend
        once its monthly AI budget is used up (an admin can raise the budget
        and requeue the job)."""
        status = await usage.budget_status_pool(self.pool, str(org_id))
        if status and status.exceeded:
            raise PermanentJobError(str(usage.BudgetExceeded(status)))
        # Set inside the handler's own task: the chunk tasks it starts inherit it.
        usage.set_usage_context(usage.UsageContext(
            feature=f"worker:{job.stage}", sink=usage.pool_sink(self.pool), org_id=str(org_id),
        ))

    async def _submission(self, job: Job, columns: str) -> dict:
        row = await self._one(
            f"select {columns} from raw_submissions where id = %s", [job.submission_id]
        )
        if row is None:
            raise PermanentJobError("The submission no longer exists.")
        return row

    # ----- extract -------------------------------------------------------

    async def extract(self, job: Job) -> StageOutcome:
        row = await self._submission(job, "original_filename, storage_path")
        data = await self.download(row["storage_path"])
        # Parsing a large PDF is CPU work; keep it off the event loop so the
        # other slots and the heartbeat keep running.
        text = await asyncio.to_thread(
            extract_text, row["original_filename"] or row["storage_path"], data
        )
        if len(text) > settings.max_upload_chars:
            raise PermanentJobError(
                f"Extracted text is {len(text):,} characters, over the "
                f"{settings.max_upload_chars:,} limit. Split the document and upload it in parts."
            )

        # Encrypted before it leaves this process: the database only ever
        # stores the envelope (a CHECK constraint refuses plaintext).
        encrypted = encrypt_text(text, str(job.submission_id))

        async def write(conn: AsyncConnection) -> None:
            await conn.execute(
                "update raw_submissions set extracted_text = %s where id = %s",
                [encrypted, job.submission_id],
            )

        return StageOutcome(write=write, next_stage="redact")

    # ----- redact --------------------------------------------------------

    async def redact(self, job: Job) -> StageOutcome:
        row = await self._submission(job, "extracted_text, org_id")
        if not row["extracted_text"]:
            raise PermanentJobError("There is no extracted text to redact.")
        await self._charge_to(job, row["org_id"])
        # Rows from before encryption was added are still plaintext.
        text = (
            decrypt_text(row["extracted_text"], str(job.submission_id))
            if is_encrypted(row["extracted_text"])
            else row["extracted_text"]
        )

        chunks = chunk_text(text, settings.redaction_chunk_chars)
        hashes = [chunk_hash(c) for c in chunks]
        results: list[RedactionChunkResult | None] = [None] * len(chunks)

        stored = await self._all(
            "select chunk_index, chunk_hash, result from redaction_chunks where submission_id = %s",
            [job.submission_id],
        )
        for checkpoint in stored:
            i = checkpoint["chunk_index"] - 1
            if i < len(chunks) and checkpoint["chunk_hash"] == hashes[i]:
                results[i] = RedactionChunkResult.model_validate(checkpoint["result"])

        todo = [i for i, result in enumerate(results) if result is None]
        if len(todo) < len(chunks):
            log.info("job %s: %d of %d chunks restored from checkpoints",
                     job.id, len(chunks) - len(todo), len(chunks))

        # At most REDACTION_CONCURRENCY calls for this document at a time.
        limit = asyncio.Semaphore(settings.redaction_concurrency)

        async def redact_one(i: int) -> None:
            async with limit:
                result = await redact_chunk_hybrid(chunks[i], i + 1, len(chunks))
            await self._checkpoint(job, i + 1, hashes[i], result)
            results[i] = result

        # return_exceptions: let every chunk that can succeed finish and be
        # checkpointed before we report the failure, so the retry has less to do.
        outcomes = await asyncio.gather(*(redact_one(i) for i in todo), return_exceptions=True)
        errors = [o for o in outcomes if isinstance(o, BaseException)]
        if errors:
            raise errors[0]

        summary = summarise([r for r in results if r is not None])
        report = {
            "findings": [f.model_dump() for f in summary["findings"]],
            "residual_risk": summary["residual_risk"],
            "chunk_count": summary["chunk_count"],
            "reason": summary["reason"],
        }
        cleared = summary["redaction_status"] == "cleared"

        async def write(conn: AsyncConnection) -> None:
            await conn.execute(
                """update raw_submissions
                   set redacted_text = %s, redaction_report = %s,
                       redaction_status = %s, redaction_error = null
                   where id = %s""",
                [summary["redacted_text"], Jsonb(report), summary["redaction_status"],
                 job.submission_id],
            )
            # The verdict is saved; the per-chunk cache has done its job.
            await conn.execute(
                "delete from redaction_chunks where submission_id = %s", [job.submission_id]
            )

        if cleared:
            return StageOutcome(write=write, next_stage="structure")
        # Risky or long: a person checks it first. Clearing it in the admin
        # queue enqueues the structure job (trigger on raw_submissions).
        return StageOutcome(write=write, final_status="waiting_review")

    async def _checkpoint(
        self, job: Job, chunk_index: int, digest: str, result: RedactionChunkResult
    ) -> None:
        async with self.pool.connection() as conn:
            await conn.execute(
                """insert into redaction_chunks (submission_id, chunk_index, chunk_hash, result)
                   values (%s, %s, %s, %s)
                   on conflict (submission_id, chunk_index)
                   do update set chunk_hash = excluded.chunk_hash, result = excluded.result,
                                 created_at = now()""",
                [job.submission_id, chunk_index, digest, Jsonb(result.model_dump())],
            )

    # ----- structure -----------------------------------------------------

    async def structure(self, job: Job) -> StageOutcome:
        row = await self._one(
            """select rs.redacted_text, rs.redaction_status::text as redaction_status,
                      rs.source_type::text as source_type, rs.org_id, rs.linked_post_id,
                      o.org_name
               from raw_submissions rs join organizations o on o.id = rs.org_id
               where rs.id = %s""",
            [job.submission_id],
        )
        if row is None:
            raise PermanentJobError("The submission no longer exists.")
        # Belt and braces: never build a post from text nobody cleared.
        if row["redaction_status"] != "cleared" or not row["redacted_text"]:
            raise PermanentJobError("The submission's redaction has not been cleared.")
        if row["linked_post_id"]:
            # The organisation already built a post from it by hand.
            return StageOutcome(post_id=row["linked_post_id"])
        await self._charge_to(job, row["org_id"])

        insight = await structure_insight(
            row["redacted_text"],
            organization_name=row["org_name"],
            source_hint=row["source_type"].replace("_", " "),
        )
        post_id = uuid.uuid4()

        async def write(conn: AsyncConnection) -> None:
            # A DRAFT: the organisation reviews and edits it, then submits it
            # for moderation like any other post.
            await conn.execute(
                """insert into posts (
                       id, org_id, title, problem, context, approach, evidence_outcome,
                       what_worked, what_failed, why_worked_or_failed, conditions, cautions,
                       would_do_differently, key_takeaway, sector, target_group, geography,
                       tags, tldr, status)
                   values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                           %s, %s, %s, %s, %s, 'draft')""",
                [
                    post_id, row["org_id"], insight.title, insight.problem, insight.context,
                    insight.approach, insight.evidence_outcome, insight.what_worked,
                    insight.what_failed, insight.why_worked_or_failed, insight.conditions,
                    insight.cautions, insight.would_do_differently, insight.key_takeaway,
                    insight.sector, insight.target_group, insight.geography, insight.tags,
                    insight.tldr,
                ],
            )
            await conn.execute(
                "update raw_submissions set linked_post_id = %s where id = %s",
                [post_id, job.submission_id],
            )

        return StageOutcome(write=write, post_id=post_id)

    # ----- embed_post ----------------------------------------------------

    async def embed_post(self, job: Job) -> StageOutcome:
        post = await self._one(
            "select title, problem, key_takeaway, status::text as status from posts where id = %s",
            [job.post_id],
        )
        if post is None or post["status"] != "approved":
            # Unpublished (or deleted) since approval: nothing to embed. If it
            # is approved again, the approval trigger queues this job again.
            return StageOutcome()

        vector = await self.embed(build_embedding_source(post))
        if len(vector) != settings.embedding_dimensions:
            raise PermanentJobError(
                f"Expected {settings.embedding_dimensions} dimensions, got {len(vector)}."
            )

        async def write(conn: AsyncConnection) -> None:
            await conn.execute(
                "update posts set embedding = %s::vector where id = %s",
                [vector_literal(vector), job.post_id],
            )

        return StageOutcome(write=write)

    # ----- retention_sweep -----------------------------------------------

    async def retention_sweep(self, job: Job) -> StageOutcome:
        """Purge raw material RETENTION_DAYS after a submission was cleared.

        Removes the uploaded file and wipes extracted_text; the redacted text
        and report stay (they are what the organisation and admins work with).
        Each purge writes an audit event. Then queues the next sweep.
        """
        due = await self._all(
            """select id, storage_path from raw_submissions
               where redaction_status = 'cleared' and purged_at is null
                 and cleared_at < now() - make_interval(days => %s)
               order by cleared_at
               limit %s""",
            [settings.retention_days, RETENTION_BATCH],
        )
        if due:
            # Files first, outside the transaction: if this run fails after
            # this point, the next one removes the same paths again, harmlessly.
            await self.remove([row["storage_path"] for row in due])
            log.info("retention: purging %d submission(s)", len(due))

        # A full batch probably means more are waiting: sweep again at once.
        next_in = 0 if len(due) == RETENTION_BATCH else settings.retention_sweep_seconds

        async def write(conn: AsyncConnection) -> None:
            for row in due:
                await conn.execute(
                    """update raw_submissions set extracted_text = null, purged_at = now()
                       where id = %s and purged_at is null""",
                    [row["id"]],
                )
                await conn.execute(
                    "select audit_append('submission.retention_purged', 'raw_submission', %s, %s)",
                    [str(row["id"]), Jsonb({"retention_days": settings.retention_days})],
                )
            await conn.execute(
                """insert into ingestion_jobs (stage, run_after)
                   values ('retention_sweep', now() + make_interval(secs => %s))
                   on conflict do nothing""",
                [next_in],
            )

        return StageOutcome(write=write)
