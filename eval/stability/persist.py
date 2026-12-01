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
    # Added in V018. Written only when the migration has run; see _available_columns.
    "content_chars",
    "content_truncated",
)

#: Tables are created by Flyway, and the eval harness may run against a database where the newest
#: migration has not been applied yet. Rather than fail the whole run (losing the numbers), the
#: writer narrows itself to the columns that exist and says which ones it skipped.
_available: set[str] | None = None


def _available_columns(connection: Any, table: str = "agent.eval_calls") -> set[str]:
    global _available
    if _available is None:
        with connection.cursor() as cursor:
            cursor.execute(
                "select column_name from information_schema.columns"
                " where table_schema = %s and table_name = %s",
                ("agent", "eval_calls"),
            )
            _available = {row[0] for row in cursor.fetchall()}
    return _available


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

    try:
        with psycopg.connect(url) as connection:
            columns = [column for column in _COLUMNS if column in _available_columns(connection)]
            missing = [column for column in _COLUMNS if column not in columns]
            if missing and not _warned:
                print(
                    "warning: eval_calls is missing columns "
                    f"{missing}; recording the rest (apply pending migrations for the full record)",
                    file=sys.stderr,
                )
                _warned = True
            placeholders = ", ".join(["%s"] * len(columns))
            statement = (
                f"INSERT INTO agent.eval_calls ({', '.join(columns)}) VALUES ({placeholders})"
            )
            with connection.cursor() as cursor:
                cursor.executemany(
                    statement,
                    [
                        tuple(
                            # A missing key must not become NULL in a NOT NULL column: one absent
                            # field would fail the whole batch, and the run would look like it
                            # persisted nothing while every other column was fine.
                            False
                            if column == "content_truncated" and row.get(column) is None
                            else row.get(column)
                            for column in columns
                        )
                        for row in rows
                    ],
                )
            connection.commit()
    except Exception as exc:  # noqa: BLE001 - history loss must not invalidate the run
        if not _warned:
            print(f"warning: could not persist eval calls ({exc})", file=sys.stderr)
            _warned = True
        return 0
    return len(rows)
