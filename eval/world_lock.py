"""One eval batch at a time per database: the fixture world is shared, so batches must not overlap.

`FixtureLoader.reset` rebuilds a single world: it deletes every fixture-owned order and the whole
`after_sales_rules` / `approval_requests` / `support_tickets` tables, then seeds one case. Its own
advisory lock only covers the reset transaction. A second batch resetting while the first one's run
is still writing would delete that run's order or rule, and the first case would be graded on a world
it never saw - a failure that reads like an Agent mistake.

The guard is a **session-level** advisory lock held on its own connection for the whole batch. A
crashed runner closes its connection and the lock goes with it, so there is no stale lock file to
clean up by hand. It is a different key from the reset lock on purpose: holding the reset key here
would make the runner's own resets fail with ``EVAL_RESET_CONFLICT``.

Only cooperating runners are excluded. A reset fired by hand (Flow Playground, curl) during a batch
is not, and the batch's results are then not trustworthy.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

__all__ = ["WORLD_LOCK_NAME", "EvalWorldBusy", "EvalWorldUnavailable", "hold_eval_world"]

WORLD_LOCK_NAME = "commerceagent-eval-world"


class EvalWorldBusy(RuntimeError):
    """Another eval batch already holds the fixture world on this database."""


class EvalWorldUnavailable(RuntimeError):
    """The database that owns the fixture world could not be reached."""


@contextmanager
def hold_eval_world(dsn: str) -> Iterator[None]:
    """Hold the eval world for the duration of the ``with`` block, or raise without waiting.

    Not waiting is deliberate: a batch that queues silently behind another looks hung, and a batch
    that started late measures a different model/afternoon than the one it is compared against.
    """
    import psycopg

    try:
        connection = psycopg.connect(dsn, connect_timeout=5, autocommit=True)
    except psycopg.OperationalError as exc:
        raise EvalWorldUnavailable(
            f"cannot reach the commerce database: {type(exc).__name__}"
        ) from exc
    try:
        row = connection.execute(
            "SELECT pg_try_advisory_lock(hashtext(%s))", (WORLD_LOCK_NAME,)
        ).fetchone()
        if row is None or row[0] is not True:
            raise EvalWorldBusy(
                "another eval batch holds the fixture world on this database; "
                "batches that reset fixtures must run one at a time"
            )
        yield
    finally:
        connection.close()
