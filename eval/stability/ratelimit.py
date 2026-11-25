"""A cross-process token bucket, and the honest reason it exists.

Single-process concurrency does **not** need Redis: an ``asyncio.Semaphore`` bounds in-flight work
in one process, and the sweep that motivated this module showed no provider rate limiting at 20 in
flight. What a semaphore cannot do is hold *one* quota across several worker processes - each
process would independently believe it may spend the full budget.

That is the only case this module serves: N processes, one budget. Everything it needs is a counter
that all of them can see and decrement atomically.

Two details that are easy to get wrong:

* the clock comes from Redis (``TIME``), not from each process. Two processes on two machines with
  drifting clocks would otherwise each "refill" the bucket on their own schedule, and the quota
  becomes decorative.
* the refill and the decrement happen in one Lua script, so two processes cannot both observe one
  token and both spend it.
"""

from __future__ import annotations

import asyncio
import os
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from redis.asyncio import Redis

__all__ = ["DEFAULT_REDIS_URL", "TokenBucket"]

DEFAULT_REDIS_URL = "redis://127.0.0.1:6379/0"


def _redis_module() -> Any:
    """Import the client only when a shared budget is actually requested.

    Importing it at module scope made every run of the eval depend on Redis being installed, even
    the single-process runs that never touch it. A missing optional dependency must not be able to
    break the path that does not use it.
    """
    try:
        import redis.asyncio as redis_asyncio
    except ModuleNotFoundError as exc:
        raise RuntimeError(
            "the 'redis' package is not installed in this interpreter; "
            "run without --qps, or install it with `uv add --dev redis`"
        ) from exc
    return redis_asyncio


#: Refill and spend in one atomic step. Returns 0 when a token was taken, otherwise the milliseconds
#: the caller must wait before one is available.
_ACQUIRE_LUA = """
local key       = KEYS[1]
local rate      = tonumber(ARGV[1])
local capacity  = tonumber(ARGV[2])
local cost      = tonumber(ARGV[3])

local now = redis.call('TIME')
local now_s = tonumber(now[1]) + tonumber(now[2]) / 1000000

local stored = redis.call('HMGET', key, 'tokens', 'ts')
local tokens = tonumber(stored[1])
local ts     = tonumber(stored[2])
if tokens == nil or ts == nil then
  tokens = capacity
  ts = now_s
end

local elapsed = now_s - ts
if elapsed < 0 then elapsed = 0 end
tokens = math.min(capacity, tokens + elapsed * rate)

local ttl_ms = math.ceil((capacity / rate) * 1000) + 60000

if tokens >= cost then
  redis.call('HSET', key, 'tokens', tokens - cost, 'ts', now_s)
  redis.call('PEXPIRE', key, ttl_ms)
  return 0
end

local wait_ms = math.ceil(((cost - tokens) / rate) * 1000)
redis.call('HSET', key, 'tokens', tokens, 'ts', now_s)
redis.call('PEXPIRE', key, ttl_ms)
return wait_ms
"""


class TokenBucket:
    """One shared budget: ``rate`` tokens per second, at most ``capacity`` banked."""

    def __init__(self, client: Redis, *, key: str, rate: float, capacity: float) -> None:
        if rate <= 0:
            raise ValueError("rate must be positive")
        if capacity < 1:
            raise ValueError("capacity must allow at least one request")
        self._client = client
        self._key = key
        self._rate = rate
        self._capacity = capacity
        self._script = client.register_script(_ACQUIRE_LUA)

    @classmethod
    def from_env(
        cls, *, key: str, rate: float, capacity: float | None = None
    ) -> tuple[TokenBucket, Any]:
        """Build a bucket pointed at ``REDIS_URL`` (or the local default)."""
        redis_asyncio = _redis_module()
        client = redis_asyncio.Redis.from_url(
            os.environ.get("REDIS_URL", DEFAULT_REDIS_URL),
            decode_responses=True,
        )
        bucket = cls(client, key=key, rate=rate, capacity=capacity or max(1.0, rate))
        return bucket, client

    async def acquire(self) -> float:
        """Take one token, waiting as long as the shared budget requires.

        Returns the seconds actually waited, which the caller can report: a run that looks fast
        because the limiter was never hit and a run that was throttled the whole time are different
        observations.
        """
        waited = 0.0
        while True:
            wait_ms = int(
                await self._script(keys=[self._key], args=[self._rate, self._capacity, 1])
            )
            if wait_ms <= 0:
                return waited
            seconds = wait_ms / 1000.0
            await asyncio.sleep(seconds)
            waited += seconds
