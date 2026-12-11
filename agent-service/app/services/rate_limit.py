"""Token-bucket rate limiting in Redis, one atomic Lua script.

Each bucket holds up to `capacity` tokens and refills continuously at
`capacity` per minute. A request needs one token from EVERY bucket it is
subject to (the user's, and the organisation's); it is allowed only if all
of them have one, and then takes one from each.

Why a Lua script: "read the token count, decide, write the new count" done
as separate commands races. Two requests can both read "1 token left", both
decide yes, and both write 0, so two requests got through on one token.
Redis runs a Lua script as one atomic step, so nothing else can run between
the read and the write. It also makes the multi-bucket check all-or-nothing,
and it reads the time from the Redis server, so app servers with different
clocks agree.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from functools import lru_cache

from app.config import settings

TOKEN_BUCKET_LUA = """
-- KEYS: the buckets. ARGV: capacity_1, per_second_1, capacity_2, per_second_2, ...
local now_parts = redis.call('TIME')
local now = tonumber(now_parts[1]) + tonumber(now_parts[2]) / 1000000
local levels = {}
local wait = 0
for i, key in ipairs(KEYS) do
  local capacity = tonumber(ARGV[2 * i - 1])
  local rate = tonumber(ARGV[2 * i])
  local state = redis.call('HMGET', key, 'tokens', 'at')
  local tokens = tonumber(state[1]) or capacity
  local at = tonumber(state[2]) or now
  tokens = math.min(capacity, tokens + math.max(0, now - at) * rate)
  levels[i] = tokens
  if tokens < 1 then
    wait = math.max(wait, (1 - tokens) / rate)
  end
end
if wait > 0 then
  return {0, tostring(wait)}
end
for i, key in ipairs(KEYS) do
  local capacity = tonumber(ARGV[2 * i - 1])
  local rate = tonumber(ARGV[2 * i])
  redis.call('HSET', key, 'tokens', levels[i] - 1, 'at', now)
  -- an idle bucket refills completely in capacity/rate seconds: forget it then
  redis.call('EXPIRE', key, math.ceil(capacity / rate) + 60)
end
return {1, '0'}
"""


@dataclass(frozen=True)
class Bucket:
    key: str
    per_minute: int

    @property
    def per_second(self) -> float:
        return self.per_minute / 60


@dataclass(frozen=True)
class Decision:
    allowed: bool
    retry_after_seconds: int


@lru_cache(maxsize=1)
def get_redis():
    import redis.asyncio as redis

    return redis.from_url(settings.redis_url, socket_timeout=2, socket_connect_timeout=2)


class TokenBucketLimiter:
    def __init__(self, client=None):
        self.client = client or get_redis()
        self._script = self.client.register_script(TOKEN_BUCKET_LUA)

    async def take(self, buckets: list[Bucket]) -> Decision:
        args: list[float] = []
        for bucket in buckets:
            args += [bucket.per_minute, bucket.per_second]
        allowed, wait = await self._script(keys=[b.key for b in buckets], args=args)
        wait_seconds = float(wait.decode() if isinstance(wait, bytes) else wait)
        return Decision(bool(int(allowed)), math.ceil(wait_seconds) if not int(allowed) else 0)


def buckets_for(user_id: str, org_id: str | None) -> list[Bucket]:
    buckets = [Bucket(f"rl:ai:user:{user_id}", settings.ai_rate_per_user_per_min)]
    if org_id:
        buckets.append(Bucket(f"rl:ai:org:{org_id}", settings.ai_rate_per_org_per_min))
    return buckets
