"""The shared token bucket: burst, refill, and the property that makes it worth a Redis.

The last test is the one that matters. A limiter that "works" per process is indistinguishable from
no limiter at all once you run two of them, so the shared-budget behaviour is asserted rather than
assumed.
"""

from __future__ import annotations

import asyncio
import sys
import time
import uuid
from pathlib import Path

import pytest
import pytest_asyncio

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "stability"))

from ratelimit import TokenBucket  # noqa: E402 - path bootstrap for the eval package

redis_asyncio = pytest.importorskip("redis.asyncio")


@pytest_asyncio.fixture
async def client():
    connection = redis_asyncio.Redis.from_url("redis://127.0.0.1:6379/0", decode_responses=True)
    try:
        await connection.ping()
    except Exception:  # noqa: BLE001 - an absent local Redis is an environment fact
        await connection.aclose()
        pytest.skip("no local Redis on 127.0.0.1:6379")
    yield connection
    await connection.aclose()


def unique_key() -> str:
    return f"test:quota:{uuid.uuid4().hex}"


@pytest.mark.asyncio
async def test_capacity_is_a_burst_not_a_rate(client) -> None:
    bucket = TokenBucket(client, key=unique_key(), rate=1.0, capacity=3)

    started = time.perf_counter()
    for _ in range(3):
        await bucket.acquire()
    burst = time.perf_counter() - started

    assert burst < 0.5, f"three banked tokens should be immediate, took {burst:.2f}s"


@pytest.mark.asyncio
async def test_exhausted_bucket_waits_about_one_over_rate(client) -> None:
    bucket = TokenBucket(client, key=unique_key(), rate=2.0, capacity=1)
    await bucket.acquire()

    started = time.perf_counter()
    await bucket.acquire()
    waited = time.perf_counter() - started

    assert 0.3 <= waited <= 1.2, f"expected about 0.5s at 2/s, waited {waited:.2f}s"


@pytest.mark.asyncio
async def test_two_clients_share_one_budget(client) -> None:
    """The whole point: process A's spending must be visible to process B."""
    key = unique_key()
    first = TokenBucket(client, key=key, rate=2.0, capacity=1)
    second = TokenBucket(client, key=key, rate=2.0, capacity=1)

    await first.acquire()
    started = time.perf_counter()
    await second.acquire()
    waited = time.perf_counter() - started

    assert waited >= 0.3, "an independent bucket would have spent instantly; this one blocked"


@pytest.mark.asyncio
async def test_concurrent_callers_cannot_both_take_the_last_token(client) -> None:
    bucket = TokenBucket(client, key=unique_key(), rate=1.0, capacity=1)
    await bucket.acquire()

    started = time.perf_counter()
    await asyncio.gather(bucket.acquire(), bucket.acquire())
    elapsed = time.perf_counter() - started

    # Two more tokens at 1/s: the pair must take at least ~1.9s in total.
    assert elapsed >= 1.5, f"two waiters spent the same token (took {elapsed:.2f}s)"
