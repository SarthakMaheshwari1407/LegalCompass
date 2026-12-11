"""Row Level Security, tested against the LOCAL Supabase Postgres.

The web app talks to Postgres as the `anon` or `authenticated` role with the
user's JWT, so RLS policies (plus the privilege-guard triggers) are the real
access control. These tests impersonate each kind of caller exactly the way
PostgREST does — `set role` plus the `request.jwt.claims` setting that
auth.uid() reads — and check what each one can select, insert and update.

Every test runs inside one transaction that is rolled back at the end, so the
users, posts and submissions created here never reach the database.

Needs `supabase start`. Without a reachable database these tests are skipped,
unless REQUIRE_DB_TESTS=1 (set in CI), where a missing database is a failure.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field

import psycopg
import pytest

from tests.db import connect_or_skip

pytestmark = pytest.mark.db

PRIVILEGE_ERRORS = (psycopg.errors.InsufficientPrivilege,)


@pytest.fixture(scope="module")
def connection() -> Iterator[psycopg.Connection]:
    with connect_or_skip(autocommit=True) as conn:
        yield conn


@dataclass
class World:
    """One transaction's worth of users and content, plus helpers to act as them."""

    conn: psycopg.Connection
    ids: dict[str, uuid.UUID] = field(default_factory=dict)

    # ----- acting as someone ---------------------------------------------

    def act_as(self, who: str | None) -> None:
        """Become `who`: None = signed-out visitor, "service" = superuser with
        service-role claims (for test setup), "service_role" = the real role
        agent-service connects as, otherwise one of the users from build()."""
        self.conn.execute("reset role")
        if who is None:
            claims, role = {"role": "anon"}, "anon"
        elif who == "service":
            claims, role = {"role": "service_role"}, None
        elif who == "service_role":
            claims, role = {"role": "service_role"}, "service_role"
        else:
            claims, role = {"sub": str(self.ids[who]), "role": "authenticated"}, "authenticated"
        self.conn.execute(
            "select set_config('request.jwt.claims', %s, true)", [json.dumps(claims)]
        )
        if role:
            self.conn.execute(f"set local role {role}")

    # ----- querying ------------------------------------------------------

    def visible(self, table: str) -> set[uuid.UUID]:
        return {row[0] for row in self.conn.execute(f"select id from {table}")}

    def scalar(self, sql: str, params: list | None = None):
        row = self.conn.execute(sql, params or []).fetchone()
        return row[0] if row else None

    def rowcount(self, sql: str, params: list | None = None) -> int:
        with self.conn.transaction():
            return self.conn.execute(sql, params or []).rowcount

    def is_denied(self, sql: str, params: list | None = None) -> bool:
        """True if Postgres refuses the statement with a privilege error.

        Runs inside a savepoint so a refusal doesn't abort the test's
        transaction.
        """
        try:
            with self.conn.transaction():
                self.conn.execute(sql, params or [])
        except PRIVILEGE_ERRORS:
            return True
        return False

    # ----- setup ---------------------------------------------------------

    def new_user(self, name: str, role: str) -> uuid.UUID:
        user_id = uuid.uuid4()
        self.ids[name] = user_id
        # handle_new_user() creates the profile row as 'individual'.
        self.conn.execute(
            "insert into auth.users (id, email, raw_user_meta_data) values (%s, %s, %s)",
            [user_id, f"{name}-{user_id}@rls.test", json.dumps({"display_name": name})],
        )
        self.conn.execute("update profiles set role = %s where id = %s", [role, user_id])
        return user_id

    def new_org(self, name: str, *, verified: bool) -> uuid.UUID:
        org_id = self.new_user(name, "org")
        self.conn.execute(
            "insert into organizations (id, org_name, verified) values (%s, %s, %s)",
            [org_id, name, verified],
        )
        return org_id

    def new_post(self, name: str, org: str, *, status: str, visibility: str) -> uuid.UUID:
        post_id = uuid.uuid4()
        self.ids[name] = post_id
        self.conn.execute(
            """insert into posts (id, org_id, title, problem, context, approach,
                                  evidence_outcome, key_takeaway, status, visibility)
               values (%s, %s, %s, 'p', 'c', 'a', 'e', 'k', %s, %s)""",
            [post_id, self.ids[org], name, status, visibility],
        )
        return post_id

    def new_submission(self, name: str, org: str) -> uuid.UUID:
        submission_id = uuid.uuid4()
        self.ids[name] = submission_id
        self.conn.execute(
            """insert into raw_submissions (id, org_id, source_type, storage_path,
                                            redaction_status, redacted_text)
               values (%s, %s, 'session_notes', %s, 'cleared', 'redacted body')""",
            [submission_id, self.ids[org], f"{self.ids[org]}/{name}.txt"],
        )
        return submission_id

    def new_comment(self, name: str, post: str, author: str) -> uuid.UUID:
        comment_id = uuid.uuid4()
        self.ids[name] = comment_id
        self.conn.execute(
            "insert into comments (id, post_id, author_id, body) values (%s, %s, %s, 'hi')",
            [comment_id, self.ids[post], self.ids[author]],
        )
        return comment_id

    def build(self) -> None:
        self.act_as("service")  # the guard triggers let the service role set anything
        self.new_user("reader", "individual")
        self.new_user("admin", "admin")
        self.new_org("org_a", verified=True)
        self.new_org("org_b", verified=True)
        self.new_org("org_new", verified=False)

        self.new_post("public_post", "org_a", status="approved", visibility="public")
        self.new_post("registered_post", "org_a", status="approved", visibility="registered")
        self.new_post("members_post", "org_b", status="approved", visibility="verified_org")
        self.new_post("draft_a", "org_a", status="draft", visibility="public")
        self.new_post("draft_b", "org_b", status="draft", visibility="public")

        self.new_submission("submission_a", "org_a")
        self.new_submission("submission_b", "org_b")

        self.new_comment("comment_on_public", "public_post", "org_b")
        self.new_comment("comment_on_draft", "draft_a", "org_a")


@pytest.fixture
def world(connection) -> Iterator[World]:
    with connection.transaction(force_rollback=True):
        w = World(connection)
        w.build()
        yield w


def ids(world: World, *names: str) -> set[uuid.UUID]:
    return {world.ids[n] for n in names}


ALL_POSTS = ("public_post", "registered_post", "members_post", "draft_a", "draft_b")
POST_INSERT = """insert into posts (org_id, title, problem, context, approach,
                                    evidence_outcome, key_takeaway, status)
                 values (%s, 't', 'p', 'c', 'a', 'e', 'k', %s)"""


# ---------------------------------------------------------------------------
# posts
# ---------------------------------------------------------------------------


def test_anonymous_sees_only_public_approved_posts(world):
    world.act_as(None)

    assert world.visible("posts") & ids(world, *ALL_POSTS) == ids(world, "public_post")


def test_reader_cannot_see_draft_or_members_only_posts(world):
    world.act_as("reader")

    assert world.visible("posts") & ids(world, *ALL_POSTS) == ids(
        world, "public_post", "registered_post"
    )


def test_unverified_org_does_not_get_members_only_posts(world):
    world.act_as("org_new")

    assert world.ids["members_post"] not in world.visible("posts")


def test_verified_org_sees_members_posts_and_its_own_drafts_only(world):
    world.act_as("org_a")

    assert world.visible("posts") & ids(world, *ALL_POSTS) == ids(
        world, "public_post", "registered_post", "members_post", "draft_a"
    )


def test_admin_sees_every_post(world):
    world.act_as("admin")

    assert ids(world, *ALL_POSTS) <= world.visible("posts")


def test_reader_and_unverified_org_cannot_create_posts(world):
    for who in ("reader", "org_new"):
        world.act_as(who)
        assert world.is_denied(POST_INSERT, [world.ids[who], "draft"]), who


def test_verified_org_can_draft_but_not_self_publish(world):
    world.act_as("org_a")

    assert not world.is_denied(POST_INSERT, [world.ids["org_a"], "draft"])
    assert world.is_denied(POST_INSERT, [world.ids["org_a"], "approved"])


def test_org_cannot_post_as_another_org(world):
    world.act_as("org_a")

    assert world.is_denied(POST_INSERT, [world.ids["org_b"], "draft"])


def test_org_cannot_edit_another_orgs_post(world):
    world.act_as("org_a")

    changed = world.rowcount(
        "update posts set title = 'hijacked' where id = %s", [world.ids["draft_b"]]
    )

    assert changed == 0


def test_org_cannot_approve_its_own_post(world):
    world.act_as("org_a")

    assert world.is_denied(
        "update posts set status = 'approved' where id = %s", [world.ids["draft_a"]]
    )


def test_reader_cannot_edit_any_post(world):
    world.act_as("reader")

    assert world.rowcount("update posts set title = 'x' where id = %s", [world.ids["public_post"]]) == 0


# ---------------------------------------------------------------------------
# raw_submissions
# ---------------------------------------------------------------------------

SUBMISSIONS = ("submission_a", "submission_b")
SUBMISSION_INSERT = """insert into raw_submissions (org_id, source_type, storage_path,
                                                    redaction_status, redacted_text)
                       values (%s, 'session_notes', %s, %s, %s) returning id"""


@pytest.mark.parametrize("who", [None, "reader", "org_new"])
def test_outsiders_see_no_raw_submissions(world, who):
    world.act_as(who)

    assert world.visible("raw_submissions") & ids(world, *SUBMISSIONS) == set()


def test_org_a_cannot_see_org_bs_raw_submissions(world):
    world.act_as("org_a")

    assert world.visible("raw_submissions") & ids(world, *SUBMISSIONS) == ids(world, "submission_a")


def test_admin_sees_all_raw_submissions(world):
    world.act_as("admin")

    assert ids(world, *SUBMISSIONS) <= world.visible("raw_submissions")


def test_unverified_org_cannot_upload(world):
    org = world.ids["org_new"]
    world.act_as("org_new")

    assert world.is_denied(SUBMISSION_INSERT, [org, f"{org}/x.txt", "processing", None])


def test_upload_cannot_skip_redaction(world):
    org = world.ids["org_a"]
    world.act_as("org_a")

    new_id = world.scalar(SUBMISSION_INSERT, [org, f"{org}/x.txt", "cleared", "fake clean text"])

    status, text = world.conn.execute(
        "select redaction_status, redacted_text from raw_submissions where id = %s", [new_id]
    ).fetchone()
    assert (status, text) == ("processing", None)


def test_upload_must_live_in_the_uploaders_own_folder(world):
    world.act_as("org_a")

    assert world.is_denied(
        SUBMISSION_INSERT,
        [world.ids["org_a"], f"{world.ids['org_b']}/x.txt", "processing", None],
    )


def test_org_cannot_clear_its_own_redaction(world):
    world.act_as("service")
    world.conn.execute(
        "update raw_submissions set redaction_status = 'needs_manual_review' where id = %s",
        [world.ids["submission_a"]],
    )
    world.act_as("org_a")

    world.rowcount(
        "update raw_submissions set redaction_status = 'cleared' where id = %s",
        [world.ids["submission_a"]],
    )

    status = world.scalar(
        "select redaction_status from raw_submissions where id = %s", [world.ids["submission_a"]]
    )
    assert status == "needs_manual_review"


def test_org_cannot_update_another_orgs_submission(world):
    world.act_as("org_a")

    changed = world.rowcount(
        "update raw_submissions set original_filename = 'x' where id = %s",
        [world.ids["submission_b"]],
    )

    assert changed == 0


# ---------------------------------------------------------------------------
# comments
# ---------------------------------------------------------------------------

COMMENT_INSERT = "insert into comments (post_id, author_id, body) values (%s, %s, 'hello')"


def test_comments_on_drafts_are_hidden_from_other_users(world):
    for who in (None, "reader", "org_b"):
        world.act_as(who)
        visible = world.visible("comments")
        assert world.ids["comment_on_draft"] not in visible, who
        assert world.ids["comment_on_public"] in visible, who


def test_post_owner_and_admin_see_draft_comments(world):
    for who in ("org_a", "admin"):
        world.act_as(who)
        assert world.ids["comment_on_draft"] in world.visible("comments"), who


def test_anonymous_and_reader_cannot_comment(world):
    world.act_as(None)
    assert world.is_denied(COMMENT_INSERT, [world.ids["public_post"], world.ids["reader"]])

    world.act_as("reader")
    assert world.is_denied(COMMENT_INSERT, [world.ids["public_post"], world.ids["reader"]])


def test_org_can_comment_on_published_posts_only(world):
    world.act_as("org_b")

    assert not world.is_denied(COMMENT_INSERT, [world.ids["public_post"], world.ids["org_b"]])
    assert world.is_denied(COMMENT_INSERT, [world.ids["draft_a"], world.ids["org_b"]])


def test_cannot_comment_as_someone_else(world):
    world.act_as("org_b")

    assert world.is_denied(COMMENT_INSERT, [world.ids["public_post"], world.ids["org_a"]])


def test_cannot_edit_someone_elses_comment(world):
    world.act_as("org_a")

    changed = world.rowcount(
        "update comments set body = 'edited' where id = %s", [world.ids["comment_on_public"]]
    )

    assert changed == 0


# ---------------------------------------------------------------------------
# organizations and profiles — privilege escalation
# ---------------------------------------------------------------------------


def test_org_cannot_set_its_own_verified_flag(world):
    world.act_as("org_new")

    world.rowcount("update organizations set verified = true where id = %s", [world.ids["org_new"]])

    world.act_as("service")
    assert world.scalar(
        "select verified from organizations where id = %s", [world.ids["org_new"]]
    ) is False


def test_new_org_cannot_register_itself_as_verified(world):
    world.act_as("service")
    user_id = world.new_user("fresh", "org")
    world.act_as("fresh")

    world.conn.execute(
        "insert into organizations (id, org_name, verified) values (%s, 'Fresh', true)", [user_id]
    )

    world.act_as("service")
    assert world.scalar("select verified from organizations where id = %s", [user_id]) is False


def test_user_cannot_promote_themselves_to_admin(world):
    world.act_as("reader")

    world.rowcount("update profiles set role = 'admin' where id = %s", [world.ids["reader"]])

    assert world.scalar("select role from profiles where id = %s", [world.ids["reader"]]) == "individual"


def test_admin_can_verify_an_org(world):
    world.act_as("admin")

    world.rowcount("update organizations set verified = true where id = %s", [world.ids["org_new"]])

    assert world.scalar(
        "select verified from organizations where id = %s", [world.ids["org_new"]]
    ) is True



# ---------------------------------------------------------------------------
# ingestion_jobs, submission_progress, idempotent uploads (Step 6)
# ---------------------------------------------------------------------------

JOBS = "select id from ingestion_jobs where submission_id = %s"


def jobs_of(world: World, submission: str) -> list[tuple]:
    return world.conn.execute(
        "select stage::text, status::text, attempts from ingestion_jobs where submission_id = %s",
        [world.ids[submission]],
    ).fetchall()


def visible_job_submissions(world: World) -> set[uuid.UUID]:
    rows = world.conn.execute("select submission_id from ingestion_jobs").fetchall()
    return {row[0] for row in rows} & ids(world, *SUBMISSIONS)


def test_every_new_submission_gets_one_queued_extract_job(world):
    world.act_as("service")

    assert jobs_of(world, "submission_a") == [("extract", "queued", 0)]
    assert jobs_of(world, "submission_b") == [("extract", "queued", 0)]


def test_org_upload_and_its_job_commit_or_roll_back_together(world):
    org = world.ids["org_a"]
    world.act_as("org_a")

    # Kept: the upload and its job are both there.
    kept = world.scalar(SUBMISSION_INSERT, [org, f"{org}/kept.txt", "processing", None])
    assert world.scalar("select count(*) from ingestion_jobs where submission_id = %s", [kept]) == 1

    # Rolled back: neither the upload nor its job survives.
    with world.conn.transaction(force_rollback=True):
        lost = world.scalar(SUBMISSION_INSERT, [org, f"{org}/lost.txt", "processing", None])
    world.act_as("service")
    assert world.scalar("select count(*) from raw_submissions where id = %s", [lost]) == 0
    assert world.scalar("select count(*) from ingestion_jobs where submission_id = %s", [lost]) == 0


def test_orgs_see_only_their_own_jobs(world):
    world.act_as("org_a")
    assert visible_job_submissions(world) == ids(world, "submission_a")

    world.act_as("org_b")
    assert visible_job_submissions(world) == ids(world, "submission_b")


@pytest.mark.parametrize("who", [None, "reader", "org_new"])
def test_outsiders_see_no_jobs(world, who):
    world.act_as(who)

    assert visible_job_submissions(world) == set()


def test_admin_sees_all_jobs(world):
    world.act_as("admin")

    assert visible_job_submissions(world) == ids(world, *SUBMISSIONS)


@pytest.mark.parametrize("who", [None, "reader", "org_a", "admin"])
def test_only_the_service_role_writes_jobs(world, who):
    submission = world.ids["submission_a"]
    world.act_as(who)

    assert world.is_denied(
        "insert into ingestion_jobs (submission_id, stage) values (%s, 'redact')", [submission]
    )
    assert world.is_denied(
        "update ingestion_jobs set status = 'succeeded' where submission_id = %s", [submission]
    )
    assert world.is_denied("delete from ingestion_jobs where submission_id = %s", [submission])


def test_service_role_can_claim_a_job(world):
    world.act_as("service_role")

    claimed = world.rowcount(
        """update ingestion_jobs
           set status = 'running', attempts = attempts + 1,
               locked_by = 'worker-1', lease_until = now() + interval '30 seconds'
           where submission_id = %s and stage = 'extract' and status = 'queued'""",
        [world.ids["submission_a"]],
    )

    assert claimed == 1
    assert jobs_of(world, "submission_a") == [("extract", "running", 1)]


def test_updated_at_moves_on_every_update(world):
    world.act_as("service")
    job_id = world.scalar(JOBS, [world.ids["submission_a"]])
    # Back-date with triggers paused (otherwise the trigger under test would
    # reset it straight to now()).
    world.conn.execute("set local session_replication_role = replica")
    world.conn.execute(
        "update ingestion_jobs set updated_at = now() - interval '1 hour' where id = %s", [job_id]
    )
    world.conn.execute("set local session_replication_role = origin")
    before = world.scalar("select updated_at from ingestion_jobs where id = %s", [job_id])

    world.conn.execute("update ingestion_jobs set attempts = 1 where id = %s", [job_id])

    assert world.scalar("select updated_at from ingestion_jobs where id = %s", [job_id]) > before


def test_one_job_per_stage_per_submission(world):
    world.act_as("service")

    with pytest.raises(psycopg.errors.UniqueViolation):
        with world.conn.transaction():
            world.conn.execute(
                "insert into ingestion_jobs (submission_id, stage) values (%s, 'extract')",
                [world.ids["submission_a"]],
            )


def test_deleting_a_submission_deletes_its_jobs(world):
    world.act_as("service")

    world.conn.execute("delete from raw_submissions where id = %s", [world.ids["submission_a"]])

    assert jobs_of(world, "submission_a") == []


PROGRESS = "select stage::text, status::text from submission_progress where submission_id = %s"


def test_progress_shows_the_latest_stage(world):
    world.act_as("service")
    world.conn.execute(
        "update ingestion_jobs set status = 'succeeded' where submission_id = %s",
        [world.ids["submission_a"]],
    )
    world.conn.execute(
        "insert into ingestion_jobs (submission_id, stage) values (%s, 'redact')",
        [world.ids["submission_a"]],
    )
    world.act_as("org_a")

    rows = world.conn.execute(PROGRESS, [world.ids["submission_a"]]).fetchall()

    assert rows == [("redact", "queued")]


def test_progress_is_private_to_the_owner_and_admins(world):
    for who in ("org_b", "reader"):
        world.act_as(who)
        assert world.conn.execute(PROGRESS, [world.ids["submission_a"]]).fetchall() == [], who

    world.act_as("admin")
    assert world.conn.execute(PROGRESS, [world.ids["submission_a"]]).fetchall() == [
        ("extract", "queued")
    ]

    world.act_as(None)
    assert world.is_denied("select * from submission_progress")


IDEMPOTENT_INSERT = """insert into raw_submissions (org_id, source_type, storage_path, client_request_id)
                       values (%s, 'session_notes', %s, %s)"""


def test_a_retried_upload_cannot_create_a_second_submission(world):
    org = world.ids["org_a"]
    request_id = uuid.uuid4()
    world.act_as("org_a")
    world.conn.execute(IDEMPOTENT_INSERT, [org, f"{org}/a.txt", request_id])

    with pytest.raises(psycopg.errors.UniqueViolation):
        with world.conn.transaction():
            world.conn.execute(IDEMPOTENT_INSERT, [org, f"{org}/a.txt", request_id])


def test_request_ids_only_need_to_be_unique_per_org(world):
    request_id = uuid.uuid4()
    for who in ("org_a", "org_b"):
        world.act_as(who)
        org = world.ids[who]
        world.conn.execute(IDEMPOTENT_INSERT, [org, f"{org}/a.txt", request_id])

    world.act_as("service")
    assert world.scalar(
        "select count(*) from raw_submissions where client_request_id = %s", [request_id]
    ) == 2


# ---------------------------------------------------------------------------
# Step 8: redaction checkpoints, embed jobs, review → structure
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("who", [None, "reader", "org_a", "admin"])
def test_redaction_checkpoints_are_service_role_only(world, who):
    world.act_as(who)

    assert world.is_denied("select * from redaction_chunks")
    assert world.is_denied(
        """insert into redaction_chunks (submission_id, chunk_index, chunk_hash, result)
           values (%s, 1, 'h', '{}')""",
        [world.ids["submission_a"]],
    )


def test_every_job_has_something_to_work_on(world):
    world.act_as("service")

    with pytest.raises(psycopg.errors.CheckViolation):
        with world.conn.transaction():
            world.conn.execute("insert into ingestion_jobs (stage) values ('embed_post')")
    with pytest.raises(psycopg.errors.CheckViolation):
        with world.conn.transaction():
            world.conn.execute("insert into ingestion_jobs (stage) values ('redact')")


def test_an_org_cannot_skip_review_by_clearing_its_own_submission(world):
    submission = world.ids["submission_a"]
    world.act_as("service")
    world.conn.execute(
        "update raw_submissions set redaction_status = 'needs_manual_review' where id = %s",
        [submission],
    )
    world.act_as("org_a")

    world.rowcount(
        "update raw_submissions set redaction_status = 'cleared' where id = %s", [submission]
    )

    world.act_as("service")
    assert world.scalar(
        "select redaction_status::text from raw_submissions where id = %s", [submission]
    ) == "needs_manual_review"
    assert world.scalar(
        "select count(*) from ingestion_jobs where submission_id = %s and stage = 'structure'",
        [submission],
    ) == 0


def test_an_admin_clearing_a_submission_queues_structure(world):
    submission = world.ids["submission_a"]
    world.act_as("service")
    world.conn.execute(
        "update raw_submissions set redaction_status = 'needs_manual_review' where id = %s",
        [submission],
    )
    world.act_as("admin")

    world.rowcount(
        "update raw_submissions set redaction_status = 'cleared' where id = %s", [submission]
    )

    world.act_as("service")
    assert world.scalar(
        "select status::text from ingestion_jobs where submission_id = %s and stage = 'structure'",
        [submission],
    ) == "queued"


def test_an_org_cannot_queue_embedding_by_approving_its_own_post(world):
    world.act_as("org_a")

    assert world.is_denied(
        "update posts set status = 'approved' where id = %s", [world.ids["draft_a"]]
    )
    world.act_as("service")
    assert world.scalar(
        "select count(*) from ingestion_jobs where post_id = %s", [world.ids["draft_a"]]
    ) == 0


# ---------------------------------------------------------------------------
# Step 10: requeue, rejection, queue stats
# ---------------------------------------------------------------------------


def kill_job(world: World, submission: str, stage: str = "extract") -> int:
    """Make the submission's job dead, as the worker does after a permanent error."""
    world.act_as("service")
    if stage != "extract":
        world.conn.execute(
            "update ingestion_jobs set status = 'succeeded' where submission_id = %s",
            [world.ids[submission]],
        )
        world.conn.execute(
            "insert into ingestion_jobs (submission_id, stage) values (%s, %s)",
            [world.ids[submission], stage],
        )
    world.conn.execute(
        """update ingestion_jobs set status = 'dead', attempts = 5, last_error = 'boom'
           where submission_id = %s and stage = %s""",
        [world.ids[submission], stage],
    )
    world.conn.execute(
        "update raw_submissions set redaction_status = 'failed', redaction_error = 'boom' where id = %s",
        [world.ids[submission]],
    )
    return world.scalar(
        "select id from ingestion_jobs where submission_id = %s and stage = %s",
        [world.ids[submission], stage],
    )


@pytest.mark.parametrize("who", [None, "reader", "org_a"])
def test_only_admins_can_requeue(world, who):
    job_id = kill_job(world, "submission_a")
    world.act_as(who)

    assert world.is_denied("select requeue_ingestion_job(%s)", [job_id])


def test_admin_requeue_resets_the_job_and_records_who(world):
    job_id = kill_job(world, "submission_a", stage="redact")
    world.act_as("admin")

    assert world.scalar("select requeue_ingestion_job(%s)", [job_id]) is True

    world.act_as("service")
    row = world.conn.execute(
        """select status::text, attempts, last_error, locked_by, requeued_by,
                  requeued_at is not null, run_after <= now()
           from ingestion_jobs where id = %s""",
        [job_id],
    ).fetchone()
    assert row == ("queued", 0, None, None, world.ids["admin"], True, True)
    # The upload is in progress again, not failed.
    assert world.scalar(
        "select redaction_status::text from raw_submissions where id = %s",
        [world.ids["submission_a"]],
    ) == "processing"


def test_requeue_only_touches_dead_jobs(world):
    world.act_as("service")
    job_id = world.scalar(
        "select id from ingestion_jobs where submission_id = %s", [world.ids["submission_a"]]
    )
    world.act_as("admin")

    assert world.scalar("select requeue_ingestion_job(%s)", [job_id]) is False  # still queued
    assert world.scalar("select requeue_ingestion_job(%s)", [999999999]) is False  # no such job


def test_a_rejected_submission_closes_its_review_and_cannot_be_requeued(world):
    submission = world.ids["submission_a"]
    world.act_as("service")
    world.conn.execute(
        "update ingestion_jobs set status = 'succeeded' where submission_id = %s", [submission]
    )
    world.conn.execute(
        """insert into ingestion_jobs (submission_id, stage, status)
           values (%s, 'redact', 'waiting_review')""",
        [submission],
    )
    world.conn.execute(
        "update raw_submissions set redaction_status = 'needs_manual_review' where id = %s",
        [submission],
    )

    world.act_as("admin")
    world.rowcount(
        """update raw_submissions
           set redaction_status = 'failed', redaction_error = 'Names left in section 3',
               reviewed_by = %s, reviewed_at = now()
           where id = %s""",
        [world.ids["admin"], submission],
    )

    world.act_as("service")
    status, error, job_id = world.conn.execute(
        """select status::text, last_error, id from ingestion_jobs
           where submission_id = %s and stage = 'redact'""",
        [submission],
    ).fetchone()
    assert (status, error) == ("dead", "Rejected in review: Names left in section 3")
    world.act_as("admin")
    assert world.scalar("select requeue_ingestion_job(%s)", [job_id]) is False


def test_queue_stats_count_and_measure_the_backlog(world):
    world.act_as("service")
    world.conn.execute(
        "update ingestion_jobs set run_after = now() - interval '10 minutes' where submission_id = %s",
        [world.ids["submission_a"]],
    )
    # submission_b's job is backing off until later: not backlog yet.
    world.conn.execute(
        "update ingestion_jobs set run_after = now() + interval '1 hour', attempts = 1 where submission_id = %s",
        [world.ids["submission_b"]],
    )

    world.act_as("admin")
    queued, oldest = world.conn.execute(
        "select queued, oldest_due_seconds from ingestion_queue_stats"
    ).fetchone()
    assert queued >= 2
    assert 595 <= oldest  # ~10 minutes, measured from run_after

    # An org's stats only count its own jobs (RLS on the underlying table).
    world.act_as("org_b")
    assert world.conn.execute("select queued, oldest_due_seconds from ingestion_queue_stats").fetchone() == (1, 0)

    world.act_as(None)
    assert world.is_denied("select * from ingestion_queue_stats")


# ---------------------------------------------------------------------------
# Step 14: audit log, encrypted extracted text
# ---------------------------------------------------------------------------


def audit_rows(world: World) -> list[dict]:
    from psycopg.rows import dict_row

    from app.services.audit import CHAIN_QUERY

    world.act_as("service")
    with world.conn.cursor(row_factory=dict_row) as cursor:
        return cursor.execute(CHAIN_QUERY).fetchall()


def events_for(world: World, target_id) -> list[tuple]:
    world.act_as("service")
    return world.conn.execute(
        "select action, actor_id from audit_events where target_id = %s order by id",
        [str(target_id)],
    ).fetchall()


def test_the_audit_chain_verifies(world):
    from app.services.audit import verify_chain

    world.act_as("service")
    for i in range(3):
        world.conn.execute("select audit_append('test.event', 'thing', %s)", [str(i)])

    rows = audit_rows(world)
    assert len(rows) >= 3
    assert verify_chain(rows) == []


def test_reviewing_moderating_and_verifying_are_audited(world):
    submission = world.ids["submission_a"]
    world.act_as("service")
    world.conn.execute(
        "update raw_submissions set redaction_status = 'needs_manual_review' where id = %s",
        [submission],
    )

    world.act_as("admin")
    world.rowcount("update raw_submissions set redaction_status = 'cleared' where id = %s", [submission])
    world.rowcount("update posts set status = 'approved' where id = %s", [world.ids["draft_a"]])
    world.rowcount("update organizations set verified = true where id = %s", [world.ids["org_new"]])
    world.conn.execute("select record_submission_view(%s)", [submission])

    admin = world.ids["admin"]
    assert events_for(world, submission) == [("redaction.approved", admin), ("submission.viewed", admin)]
    assert events_for(world, world.ids["draft_a"]) == [("post.approved", admin)]
    assert events_for(world, world.ids["org_new"]) == [("organization.verified", admin)]


def test_rejections_record_the_reason(world):
    submission = world.ids["submission_b"]
    world.act_as("service")
    world.conn.execute(
        "update raw_submissions set redaction_status = 'needs_manual_review' where id = %s",
        [submission],
    )
    world.act_as("admin")
    world.rowcount(
        "update raw_submissions set redaction_status = 'failed', redaction_error = 'Names remain' where id = %s",
        [submission],
    )

    world.act_as("service")
    details = world.scalar(
        "select details from audit_events where target_id = %s and action = 'redaction.rejected'",
        [str(submission)],
    )
    assert details == {"reason": "Names remain"}


def test_a_requeue_is_audited(world):
    job_id = kill_job(world, "submission_a")
    world.act_as("admin")
    world.scalar("select requeue_ingestion_job(%s)", [job_id])

    assert events_for(world, job_id) == [("job.requeued", world.ids["admin"])]


@pytest.mark.parametrize(
    "sql",
    ["update audit_events set action = 'x'", "delete from audit_events", "truncate audit_events"],
)
def test_the_audit_log_refuses_changes_even_from_a_superuser(world, sql):
    world.act_as("service")
    world.conn.execute("select audit_append('test.event', 'thing', '1')")
    world.conn.execute("reset role")  # postgres, the most privileged role here

    assert world.is_denied(sql)


def test_editing_a_past_event_is_detected(world):
    from app.services.audit import verify_chain

    world.act_as("service")
    for i in range(3):
        world.conn.execute("select audit_append('test.event', 'thing', %s)", [str(i)])
    middle = audit_rows(world)[-2]["id"]

    # An attacker with superuser rights switches the triggers off and edits a row.
    world.conn.execute("set local session_replication_role = replica")
    world.conn.execute("update audit_events set details = '{\"forged\": true}' where id = %s", [middle])
    world.conn.execute("set local session_replication_role = origin")

    problems = verify_chain(audit_rows(world))
    assert [(p.id, "changed" in p.reason) for p in problems] == [(middle, True)]


def test_deleting_a_past_event_is_detected(world):
    from app.services.audit import verify_chain

    world.act_as("service")
    for i in range(3):
        world.conn.execute("select audit_append('test.event', 'thing', %s)", [str(i)])
    rows = audit_rows(world)
    middle, after = rows[-2]["id"], rows[-1]["id"]

    world.conn.execute("set local session_replication_role = replica")
    world.conn.execute("delete from audit_events where id = %s", [middle])
    world.conn.execute("set local session_replication_role = origin")

    problems = verify_chain(audit_rows(world))
    assert [p.id for p in problems] == [after]  # the row after the gap no longer links


@pytest.mark.parametrize("who", [None, "reader", "org_a"])
def test_only_admins_read_the_audit_log(world, who):
    world.act_as("service")
    world.conn.execute("select audit_append('test.event', 'thing', '1')")
    world.act_as(who)

    assert world.scalar("select count(*) from audit_events") == 0  # RLS hides every row
    assert world.is_denied(
        "insert into audit_events (action, target_type, prev_hash, hash) values ('x', 'y', '', '')"
    )
    assert world.is_denied("select audit_append('forged.event', 'thing', '1')")


def test_admins_read_the_audit_log(world):
    world.act_as("service")
    world.conn.execute("select audit_append('test.event', 'thing', '1')")
    world.act_as("admin")

    assert world.scalar("select count(*) from audit_events") >= 1


def test_only_admins_can_log_a_submission_view(world):
    world.act_as("org_a")

    assert world.is_denied("select record_submission_view(%s)", [world.ids["submission_a"]])


def test_plaintext_extracted_text_is_refused(world):
    world.act_as("service")

    with pytest.raises(psycopg.errors.CheckViolation):
        with world.conn.transaction():
            world.conn.execute(
                "update raw_submissions set extracted_text = 'Ramesh, 98450 12345' where id = %s",
                [world.ids["submission_a"]],
            )


# ---------------------------------------------------------------------------
# Step 16: budgets, usage, semantic cache
# ---------------------------------------------------------------------------


def add_usage(world: World, org: str | None, cost: float) -> None:
    world.act_as("service")
    world.conn.execute(
        """insert into llm_usage (org_id, user_id, feature, model, input_tokens, output_tokens, cost_usd)
           values (%s, %s, '/test', 'fake', 100, 50, %s)""",
        [world.ids[org] if org else None, world.ids[org] if org else None, cost],
    )


def test_an_org_cannot_raise_its_own_ai_budget(world):
    world.act_as("org_a")

    world.rowcount(
        "update organizations set ai_monthly_budget_usd = 1000 where id = %s", [world.ids["org_a"]]
    )

    world.act_as("service")
    assert world.scalar(
        "select ai_monthly_budget_usd from organizations where id = %s", [world.ids["org_a"]]
    ) == 5


def test_an_admin_can_set_an_orgs_budget(world):
    world.act_as("admin")

    world.rowcount("update organizations set ai_monthly_budget_usd = 25 where id = %s", [world.ids["org_a"]])

    assert world.scalar(
        "select ai_monthly_budget_usd from organizations where id = %s", [world.ids["org_a"]]
    ) == 25


def test_budget_status_counts_this_month_only(world):
    add_usage(world, "org_a", 1.25)
    add_usage(world, "org_a", 2.00)
    world.conn.execute(
        "update llm_usage set at = now() - interval '40 days' where cost_usd = 2.00 and org_id = %s",
        [world.ids["org_a"]],
    )

    spent, budget = world.conn.execute(
        "select * from org_ai_budget_status(%s)", [world.ids["org_a"]]
    ).fetchone()

    assert (float(spent), float(budget)) == (1.25, 5.0)


@pytest.mark.parametrize("who", [None, "reader", "org_a"])
def test_clients_cannot_write_usage_or_check_budgets(world, who):
    world.act_as(who)

    assert world.is_denied(
        """insert into llm_usage (feature, model, input_tokens, output_tokens, cost_usd)
           values ('x', 'y', 1, 1, 0)"""
    )
    assert world.is_denied("select * from org_ai_budget_status(%s)", [world.ids["org_a"]])


def test_usage_is_visible_to_admins_and_to_the_org_itself(world):
    add_usage(world, "org_a", 0.5)
    add_usage(world, "org_b", 0.7)

    world.act_as("org_a")
    assert world.scalar("select count(*) from llm_usage where org_id is not null") == 1
    world.act_as("reader")
    assert world.scalar("select count(*) from llm_usage") == 0
    world.act_as("admin")
    spend = dict(world.conn.execute(
        "select org_id, spent_usd from org_ai_spend where org_id = any(%s)",
        [[world.ids["org_a"], world.ids["org_b"]]],
    ).fetchall())
    assert {k: float(v) for k, v in spend.items()} == {world.ids["org_a"]: 0.5, world.ids["org_b"]: 0.7}


def vec(first: float) -> str:
    """A 1536-dim unit-ish vector; nearby `first` values mean similar vectors."""
    return "[" + ",".join([str(first), "1.0"] + ["0"] * 1534) + "]"


def cache_answer(world: World, scope: str, post: str, first: float = 0.0) -> int:
    world.act_as("service")
    return world.scalar(
        """insert into library_answer_cache (scope, question, embedding, answer, cited_post_ids)
           values (%s, 'q', %s::vector, '{"claims": []}', array[%s]::uuid[]) returning id""",
        [scope, vec(first), world.ids[post]],
    )


def test_cache_lookup_respects_scope_and_similarity(world):
    cached = cache_answer(world, "registered", "public_post")

    def lookup(scope, first, threshold=0.95):
        return world.scalar(
            "select id from match_library_cache(%s, %s::vector, %s)", [scope, vec(first), threshold]
        )

    assert lookup("registered", 0.0) == cached        # identical question
    assert lookup("registered", 0.1) == cached        # cosine ≈ 0.995: close enough
    assert lookup("registered", 1.0) is None          # cosine ≈ 0.71: a different question
    assert lookup("anon", 0.0) is None                # same question, different scope


def test_changing_a_cited_post_invalidates_its_cached_answers(world):
    keep = cache_answer(world, "registered", "registered_post")
    drop = cache_answer(world, "registered", "public_post")

    world.conn.execute("update posts set view_count = view_count + 1 where id = %s", [world.ids["public_post"]])
    assert world.scalar("select count(*) from library_answer_cache where id = %s", [drop]) == 1  # views don't matter

    world.conn.execute("update posts set key_takeaway = 'Revised.' where id = %s", [world.ids["public_post"]])

    remaining = {row[0] for row in world.conn.execute(
        "select id from library_answer_cache where id = any(%s)", [[keep, drop]]
    ).fetchall()}
    assert remaining == {keep}


def test_unpublishing_a_cited_post_invalidates_its_cached_answers(world):
    cached = cache_answer(world, "registered", "public_post")

    world.conn.execute("update posts set status = 'rejected' where id = %s", [world.ids["public_post"]])

    assert world.scalar("select count(*) from library_answer_cache where id = %s", [cached]) == 0


@pytest.mark.parametrize("who", [None, "reader", "admin"])
def test_clients_cannot_read_the_answer_cache(world, who):
    cache_answer(world, "registered", "public_post")
    world.act_as(who)

    assert world.is_denied("select * from library_answer_cache")
    assert world.is_denied("select * from match_library_cache('registered', %s::vector, 0.5)", [vec(0.0)])
