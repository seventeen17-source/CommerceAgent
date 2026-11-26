"""Persist eval calls so a latency question can be answered from data, not from memory.

Why a separate table and not ``agent.llm_calls``: that table hangs off ``run_id``, and an eval
attempt has no run, no checkpoint and no user. Forcing it in would mean inventing a fake run to
satisfy the foreign key, or teaching every future query to filter ``source = 'APP'``.

Both shapes are the same on purpose - tokens, latency, transport error, request bytes - so the two
tables are analysed the same way while their lifecycles stay separate.
"""

from __future__ import annotations

import os
import sys
from typing import Any

__all__ = ["DEFAULT_URL", "persist"]

DEFAULT_URL = "postgresql://agent_app:agent_app_dev_only@127.0.0.1:5432/commerceagent"

_COLUMNS = (
    "batch_id",
    "dataset",
    "scenario_id",
    "attempt",
    "model_name",
    "prompt_tokens",
    "completion_tokens",
    "latency_ms",
    "usage_source",
    "transport_error",
    "http_status",
    "parse_error",
    "raw_content",
    "request_sha256",
    "request_chars",
    "request_utf8_bytes",
    # Built by the row writer since V017 and silently dropped here until now: the INSERT only
    # sends the columns listed above, so every stored eval call claimed attempts = 1 even when the
    # client had retried. "We did not record it" and "it never retried" looked identical.
    "attempts",
)

_warned = False


def persist(rows: list[dict[str, Any]]) -> int:
    """Insert eval calls. Returns how many landed.

    A database that is down must not fail an eval run: the numbers are still valid and still
    printed. It does print a warning - losing the history silently is how "we have data" quietly
    becomes false.
    """
    global _warned
    if not rows:
        return 0
    url = os.environ.get("EVAL_DATABASE_URL", DEFAULT_URL)
    try:
        import psycopg
    except ModuleNotFoundError:  # pragma: no cover - environment fact
        if not _warned:
            print("warning: psycopg missing, eval calls not persisted", file=sys.stderr)
            _warned = True
        return 0

    placeholders = ", ".join(["%s"] * len(_COLUMNS))
    statement = f"INSERT INTO agent.eval_calls ({', '.join(_COLUMNS)}) VALUES ({placeholders})"
    try:
        with psycopg.connect(url) as connection:
            with connection.cursor() as cursor:
                cursor.executemany(
                    statement, [tuple(row.get(column) for column in _COLUMNS) for row in rows]
                )
            connection.commit()
    except Exception as exc:  # noqa: BLE001 - history loss must not invalidate the run
        if not _warned:
            print(f"warning: could not persist eval calls ({exc})", file=sys.stderr)
            _warned = True
        return 0
    return len(rows)
