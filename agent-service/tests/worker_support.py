"""Helpers for tests that run the worker against the local Postgres.

Unlike the RLS tests these must COMMIT (workers use their own connections and
can't see an uncommitted transaction), so each test creates its own org and
submissions and deletes them afterwards. Deleting the org's auth user cascades
to everything the test created: profile, org, submissions, jobs, posts.

The `seed` and `pool` fixtures that use these live in conftest.py.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import Callable

import psycopg

from app.services.envelope import encrypt_text
from app.worker.runner import Worker, WorkerConfig

FAST = WorkerConfig(
    concurrency=1,
    lease_seconds=30,
    heartbeat_seconds=None,
    poll_seconds=0.02,
    shutdown_grace_seconds=0.2,
    backoff_base_seconds=0.005,
    backoff_cap_seconds=0.05,
)


class Seed:
    """Creates one verified org plus submissions, committed, and cleans up."""

    def __init__(self, conn: psycopg.Connection):
        self.conn = conn
        self.org_id = uuid.uuid4()
        # Service-role claims, so the privilege guards let setup write anything.
        conn.execute(
            "select set_config('request.jwt.claims', %s, false)",
            [json.dumps({"role": "service_role"})],
        )
        conn.execute(
            "insert into auth.users (id, email) values (%s, %s)",
            [self.org_id, f"worker-test-{self.org_id}@worker.test"],
        )
        conn.execute("update profiles set role = 'org' where id = %s", [self.org_id])
        conn.execute(
            "insert into organizations (id, org_name, verified) values (%s, 'Worker test org', true)",
            [self.org_id],
        )

    def submission(self, filename: str = "notes.txt", **columns) -> uuid.UUID:
        """One new upload; the enqueue trigger gives it an extract job.

        Extra keyword arguments set raw_submissions columns directly
        (e.g. extracted_text=..., redaction_status='cleared').
        """
        # extracted_text is stored encrypted (a CHECK constraint refuses
        # plaintext), and the envelope is bound to the row id, so it is
        # written after the row exists, exactly as the worker does.
        extracted_text = columns.pop("extracted_text", None)
        values = {
            "org_id": self.org_id,
            "source_type": "session_notes",
            "original_filename": filename,
            "storage_path": f"{self.org_id}/{uuid.uuid4()}-{filename}",
            **columns,
        }
        names = ", ".join(values)
        placeholders = ", ".join(["%s"] * len(values))
        row = self.conn.execute(
            f"insert into raw_submissions ({names}) values ({placeholders}) returning id",
            list(values.values()),
        ).fetchone()
        if extracted_text is not None:
            self.conn.execute(
                "update raw_submissions set extracted_text = %s where id = %s",
                [encrypt_text(extracted_text, str(row[0])), row[0]],
            )
        return row[0]

    def submissions(self, count: int) -> list[uuid.UUID]:
        return [self.submission(f"{i}.txt") for i in range(count)]

    def job(self, submission_id: uuid.UUID, stage: str = "extract") -> dict | None:
        row = self.conn.execute(
            """select id, stage::text, status::text, attempts, max_attempts,
                      locked_by, last_error, post_id
               from ingestion_jobs where submission_id = %s and stage = %s""",
            [submission_id, stage],
        ).fetchone()
        if row is None:
            return None
        keys = ("id", "stage", "status", "attempts", "max_attempts", "locked_by",
                "last_error", "post_id")
        return dict(zip(keys, row, strict=True))

    def column(self, submission_id: uuid.UUID, name: str):
        return self.conn.execute(
            f"select {name} from raw_submissions where id = %s", [submission_id]
        ).fetchone()[0]

    def result(self, submission_id: uuid.UUID) -> str | None:
        """Worker tests use redacted_text as the place a stage writes its result."""
        return self.column(submission_id, "redacted_text")

    def requeue_as_admin(self, job_id: int) -> bool:
        """Call requeue_ingestion_job() the way the admin queue page does."""
        admin_id = getattr(self, "admin_id", None)
        if admin_id is None:
            admin_id = self.admin_id = uuid.uuid4()
            self.conn.execute(
                "insert into auth.users (id, email) values (%s, %s)",
                [admin_id, f"worker-admin-{admin_id}@worker.test"],
            )
            self.conn.execute("update profiles set role = 'admin' where id = %s", [admin_id])
        claims = {"sub": str(admin_id), "role": "authenticated"}
        self.conn.execute(
            "select set_config('request.jwt.claims', %s, false)", [json.dumps(claims)]
        )
        try:
            return self.conn.execute(
                "select requeue_ingestion_job(%s)", [job_id]
            ).fetchone()[0]
        finally:
            self.conn.execute(
                "select set_config('request.jwt.claims', %s, false)",
                [json.dumps({"role": "service_role"})],
            )

    def cleanup(self) -> None:
        # Usage rows outlive a deleted org on purpose (spend history); a
        # test's own rows are removed so runs don't pile them up.
        self.conn.execute("delete from llm_usage where org_id = %s", [self.org_id])
        self.conn.execute("delete from auth.users where id = %s", [self.org_id])
        if getattr(self, "admin_id", None):
            self.conn.execute("delete from auth.users where id = %s", [self.admin_id])


def write_result(submission_id: uuid.UUID, value: str):
    """A result writer that APPENDS, so a result saved twice would show up."""

    async def write(conn) -> None:
        await conn.execute(
            """update raw_submissions
               set redacted_text = coalesce(redacted_text, '') || %s
               where id = %s""",
            [value, submission_id],
        )

    return write


async def run_until(
    workers: list[Worker], done: Callable[[], bool], timeout: float = 30
) -> None:
    """Run the workers until done() is true, then shut them down cleanly."""
    tasks = [asyncio.create_task(w.run()) for w in workers]
    try:
        async with asyncio.timeout(timeout):
            while not done():
                await asyncio.sleep(0.05)
    finally:
        for w in workers:
            w.stop()
        await asyncio.gather(*tasks)


def all_jobs_finished(seed: Seed, submission_ids: list[uuid.UUID]) -> Callable[[], bool]:
    def check() -> bool:
        remaining = seed.conn.execute(
            """select count(*) from ingestion_jobs
               where submission_id = any(%s) and status in ('queued', 'running')""",
            [submission_ids],
        ).fetchone()[0]
        return remaining == 0

    return check
