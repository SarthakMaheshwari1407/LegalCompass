"""Independent visibility enforcement for the service-role client.

Every other layer in this system is protected by Row Level Security. This
service is not: it holds the service-role key, so Postgres will hand it any
row it asks for. That makes it the one place where authorization has to be
written out by hand.

The rule this module exists to enforce: never assume the caller upstream
already checked. The Next.js proxy does check the session and role before
forwarding, and this module checks again anyway. That is deliberate
duplication, not redundancy — a service that can see everything has to
enforce visibility itself, or the check only ever existed in one hop that a
future refactor can quietly remove.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from fastapi import HTTPException, status
from fastapi.concurrency import run_in_threadpool

from app.clients.supabase_client import get_supabase_admin_client

logger = logging.getLogger(__name__)

POST_COLUMNS = (
    "id, org_id, title, problem, context, approach, evidence_outcome, "
    "what_worked, what_failed, why_worked_or_failed, conditions, cautions, "
    "would_do_differently, key_takeaway, sector, target_group, geography, "
    "tags, tldr, status, visibility, is_anonymous, created_at, updated_at"
)


def _not_found() -> HTTPException:
    """Hidden and nonexistent posts are intentionally indistinguishable.

    Returning 403 for a post that exists but is unpublished would confirm its
    existence to anyone probing ids.
    """
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail="That insight is not available.",
    )



@dataclass(frozen=True)
class Requester:
    """Who is asking, resolved from the database — never from the request.

    `id` is None for anonymous callers, and also when the id the caller sent
    doesn't belong to a real profile (so a made-up id grants nothing).
    """

    id: str | None = None
    role: str | None = None
    verified_org: bool = False

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


ANONYMOUS = Requester()


async def load_requester(requester_id: str | None) -> Requester:
    """Look up the requester's role and organization verification."""
    if not requester_id:
        return ANONYMOUS

    client = get_supabase_admin_client()

    def _query():
        return (
            client.table("profiles")
            .select("id, role, organizations!organizations_id_fkey(verified)")
            .eq("id", requester_id)
            .maybe_single()
            .execute()
        )

    try:
        result = await run_in_threadpool(_query)
    except Exception:  # e.g. not a uuid — treat exactly like an unknown id
        logger.warning("Could not resolve requester %r; treating as anonymous", requester_id)
        return ANONYMOUS

    profile = getattr(result, "data", None) if result else None
    if not profile:
        return ANONYMOUS

    org = profile.get("organizations") or {}
    if isinstance(org, list):
        org = org[0] if org else {}
    return Requester(
        id=profile["id"],
        role=profile.get("role"),
        verified_org=bool(org.get("verified")),
    )


def can_see_post(post: dict, requester: Requester) -> bool:
    """Mirror of the `posts_select_*` RLS policies in supabase/schema.sql.

    `post` needs org_id, status and visibility. Pure function (no database
    access), so the rules can be unit-tested directly. If those policies
    change, this function has to change with them.
    """
    # The owning organisation always sees its own work, at any status.
    if requester.id and post["org_id"] == requester.id:
        return True
    if requester.is_admin:
        return True
    if post["status"] != "approved":
        return False

    visibility = post["visibility"]
    if visibility == "public":
        return True
    if visibility == "registered":
        return requester.id is not None
    if visibility == "verified_org":
        return requester.verified_org
    # "restricted" (and anything unknown): owner and admins only.
    return False


async def load_visible_post(post_id: str, requester_id: str | None) -> dict:
    """Return the post only if this requester is genuinely allowed to see it."""
    client = get_supabase_admin_client()

    def _query():
        return (
            client.table("posts")
            .select(POST_COLUMNS)
            .eq("id", post_id)
            .maybe_single()
            .execute()
        )

    result = await run_in_threadpool(_query)
    post = getattr(result, "data", None) if result else None
    if not post:
        raise _not_found()

    requester = await load_requester(requester_id)
    if not can_see_post(post, requester):
        raise _not_found()
    return post


async def load_owned_submission(submission_id: str, requester_id: str) -> dict:
    """Load a raw_submissions row including the fields no client may ever see.

    storage_path and extracted_text are read here and never returned by any
    route — they exist only inside this process. That is the whole reason the
    client-facing `raw_submissions_review` view excludes them.

    Only the organisation that uploaded the submission, or an admin, may act
    on it. A submission that exists but belongs to someone else returns the
    same 404 as one that doesn't exist, so ids can't be probed.
    """
    client = get_supabase_admin_client()

    def _query():
        return (
            client.table("raw_submissions")
            .select("*")
            .eq("id", submission_id)
            .maybe_single()
            .execute()
        )

    result = await run_in_threadpool(_query)
    submission = getattr(result, "data", None) if result else None
    if not submission:
        raise _submission_not_found()

    if submission["org_id"] == requester_id:
        return submission
    requester = await load_requester(requester_id)
    if requester.is_admin:
        return submission

    logger.warning(
        "Requester %s tried to act on submission %s owned by %s",
        requester_id,
        submission_id,
        submission["org_id"],
    )
    raise _submission_not_found()


def _submission_not_found() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail="That submission does not exist.",
    )
