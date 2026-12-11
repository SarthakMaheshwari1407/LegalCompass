"""The Redis token bucket (needs Redis: `docker compose up -d`)."""

from __future__ import annotations

import asyncio
import os
import uuid

import pytest

from app.services.rate_limit import Bucket, TokenBucketLimiter

pytestmark = pytest.mark.db


@pytest.fixture
async def redis_client():
    import redis.asyncio as redis

    client = redis.from_url(os.getenv("REDIS_URL", "redis://localhost:6379/0"), socket_connect_timeout=2)
    try:
        await client.ping()
    except Exception as exc:  # noqa: BLE001
        await client.aclose()
        if os.getenv("REQUIRE_DB_TESTS") == "1":
            raise
        pytest.skip(f"Redis not reachable ({exc}); run `docker compose up -d`")
    yield client
    await client.aclose()


def bucket(per_minute: int) -> Bucket:
    return Bucket(f"rl:test:{uuid.uuid4()}", per_minute)


async def test_the_bucket_allows_its_capacity_then_refuses(redis_client):
    limiter = TokenBucketLimiter(redis_client)
    b = bucket(5)

    decisions = [await limiter.take([b]) for _ in range(6)]

    assert [d.allowed for d in decisions] == [True] * 5 + [False]
    assert decisions[-1].retry_after_seconds >= 1  # one token comes back in 12 s


async def test_tokens_refill_over_time(redis_client):
    limiter = TokenBucketLimiter(redis_client)
    b = bucket(60)  # one token per second
    for _ in range(60):
        assert (await limiter.take([b])).allowed
    assert not (await limiter.take([b])).allowed

    await asyncio.sleep(1.2)

    assert (await limiter.take([b])).allowed


async def test_concurrent_requests_never_exceed_the_capacity(redis_client):
    limiter = TokenBucketLimiter(redis_client)
    b = bucket(10)

    decisions = await asyncio.gather(*(limiter.take([b]) for _ in range(50)))

    assert sum(d.allowed for d in decisions) == 10  # exactly, not "about"


async def test_user_and_org_buckets_are_all_or_nothing(redis_client):
    limiter = TokenBucketLimiter(redis_client)
    user, org = bucket(20), bucket(2)
    for _ in range(2):
        assert (await limiter.take([user, org])).allowed

    refused = await limiter.take([user, org])  # the org bucket is empty

    assert not refused.allowed
    # The refused request took nothing from the user's own bucket.
    remaining = float(await redis_client.hget(user.key, "tokens"))
    assert 17.9 <= remaining <= 18.1


async def test_why_it_must_be_one_atomic_script(redis_client):
    """The same logic as separate commands (read, then write) races: requests
    interleave between the read and the write and all see the same count."""
    key = f"rl:test:{uuid.uuid4()}"
    await redis_client.set(key, 10)

    async def naive_take() -> bool:
        tokens = int(await redis_client.get(key))
        await asyncio.sleep(0)  # any await here lets another request in
        if tokens < 1:
            return False
        await redis_client.set(key, tokens - 1)
        return True

    allowed = sum(await asyncio.gather(*(naive_take() for _ in range(50))))

    assert allowed > 10  # oversubscribed; the Lua version above allows exactly 10
