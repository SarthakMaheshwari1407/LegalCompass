"""The gate in front of every AI route of the API.

In order:
  1. who is asking (requester_id in the JSON body; the web app always sends
     the signed-in viewer's id) — missing means 401;
  2. rate limit: the user's and the organisation's token buckets (Redis);
     empty means 429 with Retry-After; Redis down means 503 (fail closed: if
     we can't count, we don't spend);
  3. the organisation's monthly AI budget — used up means 402;
  4. attribution: every model call made while serving this request is
     recorded against this user, org and route (services/usage.py).
"""

from __future__ import annotations

import logging

from fastapi import HTTPException, Request, status

from app.clients.supabase_client import get_supabase_admin_client
from app.services import usage
from app.services.access import load_requester
from app.services.rate_limit import TokenBucketLimiter, buckets_for

log = logging.getLogger(__name__)

_limiter: TokenBucketLimiter | None = None


def limiter() -> TokenBucketLimiter:
    global _limiter
    if _limiter is None:
        _limiter = TokenBucketLimiter()
    return _limiter


async def ai_guard(request: Request) -> None:
    try:
        body = await request.json()
    except ValueError:
        body = {}
    requester_id = body.get("requester_id") if isinstance(body, dict) else None
    if not requester_id:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "A signed-in requester is required.")

    requester = await load_requester(requester_id)
    if requester.id is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Unknown requester.")
    # In this data model an organisation is one account, so its id is the org id.
    org_id = requester.id if requester.role == "org" else None

    try:
        decision = await limiter().take(buckets_for(requester.id, org_id))
    except Exception as exc:  # noqa: BLE001
        log.exception("rate limiter unavailable")
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "The AI service is not available right now. Please try again later.",
        ) from exc
    if not decision.allowed:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many AI requests. Please wait a moment and try again.",
            headers={"Retry-After": str(max(1, decision.retry_after_seconds))},
        )

    client = get_supabase_admin_client()
    if org_id:
        budget = await usage.budget_status_rest(client, org_id)
        if budget and budget.exceeded:
            raise HTTPException(status.HTTP_402_PAYMENT_REQUIRED, str(usage.BudgetExceeded(budget)))

    usage.set_usage_context(usage.UsageContext(
        feature=request.url.path, sink=usage.supabase_sink(client),
        org_id=org_id, user_id=requester.id,
    ))
