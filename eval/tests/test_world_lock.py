"""Two eval batches must not share the fixture world at the same time.

Needs the local PostgreSQL (127.0.0.1:5432) and psycopg; skipped where either is missing, which
includes the dataset-only CI job.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

psycopg = pytest.importorskip("psycopg")

from world_lock import (  # noqa: E402 - path set above
    EvalWorldBusy,
    EvalWorldUnavailable,
    hold_eval_world,
)

DSN = "postgresql://commerce_app:commerce_app_dev_only@127.0.0.1:5432/commerceagent"
RESET_LOCK_NAME = "commerceagent-eval-fixture-reset"


@pytest.fixture(autouse=True)
def _database_is_up() -> None:
    try:
        psycopg.connect(DSN, connect_timeout=2).close()
    except psycopg.OperationalError:
        pytest.skip("local PostgreSQL is not reachable")


def test_a_second_batch_is_refused_while_the_first_holds_the_world() -> None:
    with hold_eval_world(DSN), pytest.raises(EvalWorldBusy), hold_eval_world(DSN):
        pass


def test_the_world_is_free_again_once_the_first_batch_ends() -> None:
    with hold_eval_world(DSN):
        pass
    with hold_eval_world(DSN):
        pass


def test_holding_the_world_does_not_block_the_runners_own_resets() -> None:
    # FixtureLoader.reset takes this transaction lock on a separate connection. If the world lock
    # shared its key, every reset inside a batch would fail with EVAL_RESET_CONFLICT.
    with hold_eval_world(DSN), psycopg.connect(DSN, connect_timeout=2) as connection:
        row = connection.execute(
            "SELECT pg_try_advisory_xact_lock(CAST(hashtext(%s) AS BIGINT))",
            (RESET_LOCK_NAME,),
        ).fetchone()
        assert row == (True,)


def test_an_unreachable_database_is_reported_as_such() -> None:
    with (
        pytest.raises(EvalWorldUnavailable),
        hold_eval_world("postgresql://nobody:x@127.0.0.1:1/none"),
    ):
        pass
