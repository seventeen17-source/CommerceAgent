"""A task that keeps coming back must eventually stop coming back.

Without a rejection counter, "reclaim" turns a poisoned task into a permanent queue resident: it is
moved back, fails the same way, and is moved back again. This test asserts the stopping condition -
the counter increments atomically with the move, and the task lands on the dead list instead of the
task queue once it crosses the limit.
"""

from __future__ import annotations

import json
import sys
import uuid
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "stability"))

import distributed as queue

redis_module = pytest.importorskip("redis")


@pytest.fixture
def client():
    connection = redis_module.Redis.from_url("redis://127.0.0.1:6379/0", decode_responses=True)
    try:
        connection.ping()
    except Exception:
        connection.close()
        pytest.skip("no local Redis on 127.0.0.1:6379")
    yield connection
    connection.close()


def _payload() -> str:
    return json.dumps(
        {
            "taskId": f"deadletter-{uuid.uuid4().hex}",
            "scenarioId": "test-poison",
            "request": "poison",
            "expect": {},
            "attempt": 1,
        },
        ensure_ascii=False,
    )


def test_a_task_is_killed_after_max_rejects(client):
    payload = _payload()
    try:
        # No claim timestamp: that is the "worker died between the move and the stamp" shape, which
        # reclaim treats as stale on purpose.
        client.lpush(queue.PROCESSING_KEY, payload)

        for _ in range(queue.MAX_REJECTS):
            moved, killed = queue._reclaim(client, 0)
            assert moved >= 1
            assert killed == 0
            assert payload in client.lrange(queue.TASKS_KEY, 0, -1)
            # Put it back in flight the way a worker would.
            client.lrem(queue.TASKS_KEY, 0, payload)
            client.lpush(queue.PROCESSING_KEY, payload)

        moved, killed = queue._reclaim(client, 0)
        assert killed == 1
        assert payload in client.lrange(queue.DEAD_KEY, 0, -1)
        assert payload not in client.lrange(queue.TASKS_KEY, 0, -1)
        assert client.hget(queue.REJECTS_KEY, payload) is None
    finally:
        for key in (queue.TASKS_KEY, queue.PROCESSING_KEY, queue.DEAD_KEY):
            client.lrem(key, 0, payload)
        client.hdel(queue.STARTED_KEY, payload)
        client.hdel(queue.REJECTS_KEY, payload)
