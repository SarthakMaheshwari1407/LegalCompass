"""The real pipeline stages, run by a real worker on the local Postgres.

The LLM is FakeLLM (scripted per test), storage is a dict of fake files, and
embeddings are a fixed fake vector: no network and no API keys. Each test
creates its own org and submissions and deletes them afterwards.
"""

from __future__ import annotations

import asyncio
import dataclasses
import re
import uuid

import pytest

from app.clients.fake_llm import FakeLLMError
from app.config import settings
from app.schemas.response_schemas import RedactionChunkResult, StructuredInsight
from app.worker import pipeline as pipeline_module
from app.worker.jobs import claim_job
from app.services.envelope import decrypt_text
from app.worker.pipeline import Pipeline, chunk_hash
from app.worker.runner import Worker
from tests.worker_support import FAST, Seed

pytestmark = pytest.mark.db

CHUNK_RE = re.compile(r"Chunk (\d+) of (\d+)")
FAKE_VECTOR = [0.25] * settings.embedding_dimensions


class FakeStorage:
    """Stands in for the private storage bucket: storage_path -> bytes."""

    def __init__(self):
        self.files: dict[str, bytes] = {}

    async def download(self, path: str) -> bytes:
        if path not in self.files:
            raise FileNotFoundError(path)
        return self.files[path]

    async def remove(self, paths: list[str]) -> None:
        for path in paths:
            self.files.pop(path, None)  # like storage: removing a missing file is fine


@pytest.fixture
def storage() -> FakeStorage:
    return FakeStorage()


@pytest.fixture
def worker(pool, storage) -> Worker:
    async def fake_embed(text: str) -> list[float]:
        return FAKE_VECTOR

    pipeline = Pipeline(pool, download=storage.download, remove=storage.remove, embed=fake_embed)
    # The retention sweep has its own tests: leave the system's sweep job alone.
    handlers = {stage: h for stage, h in pipeline.handlers().items() if stage != "retention_sweep"}
    return Worker(pool, handlers=handlers, config=FAST)


@pytest.fixture
def tune(monkeypatch):
    """Override pipeline settings (chunk size, limits) for one test."""

    def apply(**overrides) -> None:
        patched = dataclasses.replace(pipeline_module.settings, **overrides)
        monkeypatch.setattr(pipeline_module, "settings", patched)
        # summarise() reads the auto-clear limit from the redaction module.
        from app.services import redaction

        monkeypatch.setattr(redaction, "settings", patched)

    return apply


def upload(seed: Seed, storage: FakeStorage, text: str, filename: str = "notes.txt") -> uuid.UUID:
    submission_id = seed.submission(filename)
    path = seed.column(submission_id, "storage_path")
    storage.files[path] = text.encode("utf-8")
    return submission_id


async def step(worker: Worker) -> None:
    """Claim the next due job and run it exactly as the worker loop would."""
    job = await claim_job(
        worker.pool, worker.worker_id, worker.config.lease_seconds, list(worker.handlers)
    )
    assert job is not None, "expected a due job"
    await worker.run_job(job)


def clean_redaction(prompt: str) -> dict:
    index = CHUNK_RE.search(prompt).group(1)
    return {"redacted_text": f"[clean {index}]", "residual_risk": "none"}


INSIGHT = {
    "title": "PLV camps raise legal-aid uptake",
    "problem": "Few people used legal aid.",
    "context": "Rural district, 2025.",
    "approach": "Weekly paralegal camps.",
    "evidence_outcome": "Applications doubled.",
    "key_takeaway": "Go to where people are.",
    "tldr": "Camps worked.",
    "confidence": "medium",
    "sector": ["access to justice"],
    "tags": ["plv"],
}


# ---------------------------------------------------------------------------
# extract
# ---------------------------------------------------------------------------


async def test_extract_stores_the_text_and_queues_redact(seed, storage, worker):
    submission = upload(seed, storage, "Session notes.\n\nSecond paragraph.")

    await step(worker)

    stored = seed.column(submission, "extracted_text")
    assert stored.startswith("enc:v1:test-1:")  # never plaintext in the database
    assert "Session notes" not in stored
    assert decrypt_text(stored, str(submission)) == "Session notes.\nSecond paragraph."
    assert seed.job(submission, "extract")["status"] == "succeeded"
    assert seed.job(submission, "redact")["status"] == "queued"


@pytest.mark.parametrize(
    ("filename", "content", "message"),
    [
        ("photo.png", "not a document", "Unsupported file type"),
        ("empty.txt", "   \n  ", "no extractable text"),
    ],
)
async def test_unreadable_files_fail_permanently(seed, storage, worker, filename, content, message):
    submission = upload(seed, storage, content, filename)

    await step(worker)

    job = seed.job(submission, "extract")
    assert (job["status"], job["attempts"]) == ("dead", 1)
    assert message in job["last_error"]
    assert seed.column(submission, "redaction_status") == "failed"
    assert seed.job(submission, "redact") is None


async def test_too_much_text_fails_permanently(seed, storage, worker, tune):
    tune(max_upload_chars=20)
    submission = upload(seed, storage, "x" * 50)

    await step(worker)

    job = seed.job(submission, "extract")
    assert job["status"] == "dead"
    assert "over the 20 limit" in job["last_error"]


async def test_storage_errors_are_retried(seed, worker):
    submission = seed.submission("missing.txt")  # never put in FakeStorage

    await step(worker)

    job = seed.job(submission, "extract")
    assert (job["status"], job["attempts"]) == ("queued", 1)
    assert "FileNotFoundError" in job["last_error"]


# ---------------------------------------------------------------------------
# redact
# ---------------------------------------------------------------------------


def extracted(seed: Seed, text: str) -> uuid.UUID:
    """A submission whose extract stage already ran: its redact job is due."""
    submission = seed.submission(extracted_text=text)
    seed.conn.execute(
        "update ingestion_jobs set status = 'succeeded' where submission_id = %s", [submission]
    )
    seed.conn.execute(
        "insert into ingestion_jobs (submission_id, stage) values (%s, 'redact')", [submission]
    )
    return submission


def paragraphs(count: int) -> str:
    """`count` paragraphs that each fill one 50-character chunk."""
    return "\n\n".join(f"Paragraph {i} " + "z" * 30 for i in range(1, count + 1))


async def test_clean_redaction_clears_and_queues_structure(seed, worker, fake_llm):
    fake_llm.respond_with(RedactionChunkResult, clean_redaction)
    submission = extracted(seed, "Ramesh called from 98450 00000.")

    await step(worker)

    assert seed.column(submission, "redaction_status") == "cleared"
    assert seed.column(submission, "redacted_text") == "[clean 1]"
    assert seed.column(submission, "redaction_report")["residual_risk"] == "none"
    assert seed.job(submission, "redact")["status"] == "succeeded"
    assert seed.job(submission, "structure")["status"] == "queued"
    checkpoints = seed.conn.execute(
        "select count(*) from redaction_chunks where submission_id = %s", [submission]
    ).fetchone()[0]
    assert checkpoints == 0  # removed once the verdict is saved


async def test_risky_redaction_waits_for_review(seed, worker, fake_llm):
    fake_llm.respond_with(
        RedactionChunkResult,
        lambda _: {"redacted_text": "[text]", "residual_risk": "high", "residual_note": "unique role"},
    )
    submission = extracted(seed, "Text with an indirect identifier.")

    await step(worker)

    assert seed.column(submission, "redaction_status") == "needs_manual_review"
    assert seed.job(submission, "redact")["status"] == "waiting_review"
    assert seed.job(submission, "structure") is None  # nothing is built before a human looks


async def test_retry_only_resends_chunks_without_a_checkpoint(seed, worker, fake_llm, tune):
    tune(redaction_chunk_chars=50, redaction_max_auto_chunks=10)
    failed_once = False

    def respond(prompt: str) -> dict:
        nonlocal failed_once
        if CHUNK_RE.search(prompt).group(1) == "3" and not failed_once:
            failed_once = True
            raise FakeLLMError(429, "rate limited")
        return clean_redaction(prompt)

    fake_llm.respond_with(RedactionChunkResult, respond)
    submission = extracted(seed, paragraphs(5))

    await step(worker)  # attempt 1: chunk 3 fails, the other four are saved

    job = seed.job(submission, "redact")
    assert (job["status"], job["attempts"]) == ("queued", 1)
    saved = seed.conn.execute(
        "select chunk_index from redaction_chunks where submission_id = %s order by 1",
        [submission],
    ).fetchall()
    assert [row[0] for row in saved] == [1, 2, 4, 5]

    fake_llm.calls.clear()
    seed.conn.execute(
        "update ingestion_jobs set run_after = now() where id = %s", [job["id"]]
    )
    await step(worker)  # attempt 2

    resent = [CHUNK_RE.search(call.user_prompt).group(1) for call in fake_llm.calls]
    assert resent == ["3"]  # chunks 1, 2, 4 and 5 came from checkpoints
    assert seed.job(submission, "redact")["status"] == "succeeded"
    assert seed.column(submission, "redacted_text") == (
        "[clean 1]\n\n[clean 2]\n\n[clean 3]\n\n[clean 4]\n\n[clean 5]"
    )


async def test_a_checkpoint_for_different_text_is_not_reused(seed, worker, fake_llm):
    fake_llm.respond_with(RedactionChunkResult, clean_redaction)
    submission = extracted(seed, "The current text.")
    seed.conn.execute(
        """insert into redaction_chunks (submission_id, chunk_index, chunk_hash, result)
           values (%s, 1, %s, '{"redacted_text": "STALE", "residual_risk": "none"}')""",
        [submission, chunk_hash("Some older text.")],
    )

    await step(worker)

    assert len(fake_llm.calls) == 1
    assert seed.column(submission, "redacted_text") == "[clean 1]"


async def test_llm_calls_per_document_are_limited(seed, worker, tune, monkeypatch):
    tune(redaction_chunk_chars=50, redaction_max_auto_chunks=10, redaction_concurrency=2)
    in_flight = peak = 0

    async def slow_redact(chunk: str, index: int, total: int) -> RedactionChunkResult:
        nonlocal in_flight, peak
        in_flight += 1
        peak = max(peak, in_flight)
        await asyncio.sleep(0.02)
        in_flight -= 1
        return RedactionChunkResult(redacted_text=f"[{index}]", residual_risk="none")

    monkeypatch.setattr(pipeline_module, "redact_chunk_hybrid", slow_redact)
    submission = extracted(seed, paragraphs(6))

    await step(worker)

    assert peak == 2
    assert seed.column(submission, "redaction_status") == "cleared"


# ---------------------------------------------------------------------------
# structure
# ---------------------------------------------------------------------------


def cleared(seed: Seed, redacted_text: str = "[redacted notes]") -> uuid.UUID:
    """A submission whose redaction is cleared: its structure job is due."""
    submission = seed.submission(redacted_text=redacted_text, redaction_status="cleared")
    seed.conn.execute(
        "update ingestion_jobs set status = 'succeeded' where submission_id = %s", [submission]
    )
    seed.conn.execute(
        "insert into ingestion_jobs (submission_id, stage) values (%s, 'structure')", [submission]
    )
    return submission


async def test_structure_creates_a_linked_draft_post(seed, worker, fake_llm):
    fake_llm.respond_with(StructuredInsight, lambda _: INSIGHT)
    submission = cleared(seed)

    await step(worker)

    post_id = seed.column(submission, "linked_post_id")
    assert post_id is not None
    post = seed.conn.execute(
        "select org_id, status::text, title, key_takeaway, sector from posts where id = %s",
        [post_id],
    ).fetchone()
    assert post == (seed.org_id, "draft", INSIGHT["title"], INSIGHT["key_takeaway"], ["access to justice"])
    job = seed.job(submission, "structure")
    assert (job["status"], job["post_id"]) == ("succeeded", post_id)
    # The model saw only the redacted text.
    assert "[redacted notes]" in fake_llm.calls[0].user_prompt


async def test_structure_refuses_text_that_was_not_cleared(seed, worker, fake_llm):
    submission = cleared(seed)
    seed.conn.execute(
        "update raw_submissions set redaction_status = 'needs_manual_review' where id = %s",
        [submission],
    )

    await step(worker)

    assert seed.job(submission, "structure")["status"] == "dead"
    assert fake_llm.calls == []  # nothing was sent to the model
    assert seed.column(submission, "linked_post_id") is None


# ---------------------------------------------------------------------------
# admin review → structure, approval → embed_post
# ---------------------------------------------------------------------------


async def test_clearing_a_reviewed_submission_queues_structure(seed, worker, fake_llm):
    fake_llm.respond_with(
        RedactionChunkResult, lambda _: {"redacted_text": "[text]", "residual_risk": "medium"}
    )
    submission = extracted(seed, "Text needing a human check.")
    await step(worker)
    assert seed.job(submission, "redact")["status"] == "waiting_review"

    # The admin clears it in the ingestion queue (same UPDATE the web route runs).
    seed.conn.execute(
        "update raw_submissions set redaction_status = 'cleared' where id = %s", [submission]
    )

    assert seed.job(submission, "redact")["status"] == "succeeded"
    assert seed.job(submission, "structure")["status"] == "queued"


def draft_post(seed: Seed) -> uuid.UUID:
    post_id = uuid.uuid4()
    seed.conn.execute(
        """insert into posts (id, org_id, title, problem, context, approach,
                              evidence_outcome, key_takeaway, status)
           values (%s, %s, 'Embeddable', 'p', 'c', 'a', 'e', 'k', 'pending')""",
        [post_id, seed.org_id],
    )
    return post_id


def embed_job(seed: Seed, post_id: uuid.UUID) -> tuple | None:
    return seed.conn.execute(
        """select status::text, attempts, submission_id from ingestion_jobs
           where post_id = %s and stage = 'embed_post'""",
        [post_id],
    ).fetchone()


async def test_approving_a_post_queues_and_runs_embedding(seed, worker):
    post_id = draft_post(seed)
    assert embed_job(seed, post_id) is None

    seed.conn.execute("update posts set status = 'approved' where id = %s", [post_id])
    assert embed_job(seed, post_id) == ("queued", 0, None)  # a post's job, no upload needed

    await step(worker)

    assert embed_job(seed, post_id)[0] == "succeeded"
    stored = seed.conn.execute(
        "select vector_dims(embedding) from posts where id = %s", [post_id]
    ).fetchone()[0]
    assert stored == settings.embedding_dimensions


async def test_reapproval_requeues_the_same_embed_job(seed, worker):
    post_id = draft_post(seed)
    seed.conn.execute("update posts set status = 'approved' where id = %s", [post_id])
    await step(worker)

    seed.conn.execute("update posts set status = 'pending' where id = %s", [post_id])
    seed.conn.execute("update posts set status = 'approved' where id = %s", [post_id])

    assert embed_job(seed, post_id) == ("queued", 0, None)
    count = seed.conn.execute(
        "select count(*) from ingestion_jobs where post_id = %s and stage = 'embed_post'", [post_id]
    ).fetchone()[0]
    assert count == 1


async def test_a_post_unpublished_before_embedding_is_skipped(seed, worker):
    post_id = draft_post(seed)
    seed.conn.execute("update posts set status = 'approved' where id = %s", [post_id])
    seed.conn.execute("update posts set status = 'rejected' where id = %s", [post_id])

    await step(worker)

    assert embed_job(seed, post_id)[0] == "succeeded"
    assert seed.conn.execute(
        "select embedding is null from posts where id = %s", [post_id]
    ).fetchone()[0]


# ---------------------------------------------------------------------------
# the whole thing
# ---------------------------------------------------------------------------


async def test_upload_to_draft_post_end_to_end(seed, storage, worker, fake_llm):
    fake_llm.respond_with(RedactionChunkResult, clean_redaction)
    fake_llm.respond_with(StructuredInsight, lambda _: INSIGHT)
    submission = upload(seed, storage, "Notes from the camp.\n\nWhat worked and why.")

    task = asyncio.create_task(worker.run())
    try:
        async with asyncio.timeout(20):
            while seed.column(submission, "linked_post_id") is None:
                await asyncio.sleep(0.05)
    finally:
        worker.stop()
        await task

    stages = seed.conn.execute(
        """select stage::text, status::text from ingestion_jobs
           where submission_id = %s order by id""",
        [submission],
    ).fetchall()
    assert stages == [("extract", "succeeded"), ("redact", "succeeded"), ("structure", "succeeded")]
    progress = seed.conn.execute(
        "select stage::text, status::text from submission_progress where submission_id = %s",
        [submission],
    ).fetchone()
    assert progress == ("structure", "succeeded")


# ---------------------------------------------------------------------------
# dead-letter queue: requeue from the admin queue
# ---------------------------------------------------------------------------


async def test_a_requeued_dead_job_runs_again(seed, storage, worker):
    submission = seed.submission("late.txt")  # the file isn't in storage yet
    seed.conn.execute(
        "update ingestion_jobs set max_attempts = 1 where submission_id = %s", [submission]
    )
    await step(worker)
    job = seed.job(submission, "extract")
    assert job["status"] == "dead"
    assert seed.column(submission, "redaction_status") == "failed"

    # The file turns up; an admin requeues the job from the Dead tab.
    storage.files[seed.column(submission, "storage_path")] = b"Notes that arrived late."
    assert seed.requeue_as_admin(job["id"]) is True
    assert seed.column(submission, "redaction_status") == "processing"
    await step(worker)

    job = seed.job(submission, "extract")
    assert (job["status"], job["attempts"]) == ("succeeded", 1)
    assert seed.job(submission, "redact")["status"] == "queued"


async def test_a_dead_structure_job_keeps_the_cleared_redaction(seed, worker, fake_llm):
    fake_llm.respond_with(StructuredInsight, lambda _: INSIGHT)
    submission = cleared(seed)
    fake_llm.fail_next("400")

    await step(worker)

    job = seed.job(submission, "structure")
    assert job["status"] == "dead"
    # The redaction is still valid, so a requeue can build the draft from it.
    assert seed.column(submission, "redaction_status") == "cleared"
    assert seed.requeue_as_admin(job["id"]) is True
    await step(worker)
    assert seed.job(submission, "structure")["status"] == "succeeded"
    assert seed.column(submission, "linked_post_id") is not None


# ---------------------------------------------------------------------------
# retention sweep
# ---------------------------------------------------------------------------


@pytest.fixture
def sweeper(pool, storage) -> Worker:
    """A worker that only runs the retention sweep, with fake storage."""
    pipeline = Pipeline(pool, download=storage.download, remove=storage.remove)
    return Worker(pool, handlers={"retention_sweep": pipeline.retention_sweep}, config=FAST)


def sweep_is_due(seed: Seed) -> None:
    """Make sure a sweep job exists and is due now (the system keeps one queued)."""
    seed.conn.execute(
        """insert into ingestion_jobs (stage)
           select 'retention_sweep' where not exists (
               select 1 from ingestion_jobs where stage = 'retention_sweep' and status = 'queued')"""
    )
    seed.conn.execute(
        "update ingestion_jobs set run_after = now() where stage = 'retention_sweep' and status = 'queued'"
    )


def cleared_days_ago(seed: Seed, storage: FakeStorage, days: int) -> uuid.UUID:
    submission = seed.submission(
        "old-notes.txt", redaction_status="cleared", redacted_text="[REDACTED: PERSON] said…",
        extracted_text="Ramesh said…",
    )
    storage.files[seed.column(submission, "storage_path")] = b"Ramesh said..."
    seed.conn.execute(
        "update raw_submissions set cleared_at = now() - make_interval(days => %s) where id = %s",
        [days, submission],
    )
    return submission


async def test_retention_purges_raw_material_after_n_days(seed, storage, sweeper):
    old = cleared_days_ago(seed, storage, settings.retention_days + 1)
    recent = cleared_days_ago(seed, storage, 5)
    sweep_is_due(seed)

    await step(sweeper)

    # The old upload's raw file and extracted text are gone; what people work
    # with (the redacted text) stays.
    assert seed.column(old, "storage_path") not in storage.files
    assert seed.column(old, "extracted_text") is None
    assert seed.column(old, "purged_at") is not None
    assert seed.column(old, "redacted_text") == "[REDACTED: PERSON] said…"
    event = seed.conn.execute(
        "select action, details from audit_events where target_id = %s", [str(old)]
    ).fetchone()
    assert event == ("submission.retention_purged", {"retention_days": settings.retention_days})

    # The recent one is untouched.
    assert seed.column(recent, "storage_path") in storage.files
    assert seed.column(recent, "extracted_text") is not None
    assert seed.column(recent, "purged_at") is None


async def test_each_sweep_schedules_the_next(seed, storage, sweeper):
    sweep_is_due(seed)

    await step(sweeper)

    waiting = seed.conn.execute(
        """select count(*), min(run_after) > now() + interval '50 minutes'
           from ingestion_jobs where stage = 'retention_sweep' and status = 'queued'"""
    ).fetchone()
    assert waiting == (1, True)  # exactly one, about an hour out


# ---------------------------------------------------------------------------
# AI budget and usage attribution in the worker
# ---------------------------------------------------------------------------


async def test_worker_usage_is_charged_to_the_submissions_org(seed, worker, fake_llm):
    fake_llm.respond_with(RedactionChunkResult, clean_redaction)
    submission = extracted(seed, "Ramesh called about the camp.")

    await step(worker)

    rows = seed.conn.execute(
        "select feature, model, input_tokens > 0, cost_usd > 0 from llm_usage where org_id = %s",
        [seed.org_id],
    ).fetchall()
    assert rows == [("worker:redact", "fake", True, True)]
    assert seed.job(submission, "redact")["status"] == "succeeded"


async def test_worker_stops_spending_when_the_org_budget_is_used(seed, worker, fake_llm):
    seed.conn.execute("update organizations set ai_monthly_budget_usd = 0 where id = %s", [seed.org_id])
    submission = extracted(seed, "Text that would cost tokens to redact.")

    await step(worker)

    job = seed.job(submission, "redact")
    assert job["status"] == "dead" and "monthly AI budget" in job["last_error"]
    assert fake_llm.calls == []  # nothing was spent
