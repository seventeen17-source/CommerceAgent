"""Cross-owner, read-only operator views: aggregate metrics and single-run replay.

Every handler checks the role *before* touching the store. A customer request therefore never
loads another principal's run into this process, not even to discard it.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict

from app.agent.state import PrincipalRole
from app.api.runs import AgentRunView, RunEvent, _http_error_for, _parse_run_id, _timeline, _view_of
from app.security.dependencies import AuthenticatedCall, authenticate, get_run_store
from app.trace.errors import RunNotFoundError

if TYPE_CHECKING:
    from app.trace.checkpoint import RunRecord
    from app.trace.store import RunStore

router = APIRouter(
    prefix="/agent/operations",
    tags=["operations"],
    dependencies=[Depends(authenticate)],
)
AuthenticatedDep = Annotated[AuthenticatedCall, Depends(authenticate)]
StoreDep = Annotated["RunStore", Depends(get_run_store)]


class AutoResolutionMetric(BaseModel):
    """A ratio that always carries its auditable numerator, denominator, and definition."""

    model_config = ConfigDict(extra="forbid")

    numerator: int
    denominator: int
    rate: float | None
    definition: str


class AgentOperationsMetrics(BaseModel):
    model_config = ConfigDict(extra="forbid")

    runs_today: int
    successful_runs_today: int
    failed_runs_today: int
    auto_resolution: AutoResolutionMetric
    window_started_at: datetime
    as_of: datetime


_OPERATOR_ROLES = frozenset({PrincipalRole.APPROVER, PrincipalRole.SUPPORT})


def _require_operator(call: AuthenticatedCall) -> None:
    """Role gate for every operations endpoint, applied before anything is read.

    A customer gets 403 here even for their own run: ownership is not the question on this surface,
    and customers already have the owner-scoped ``/agent/runs`` endpoints.
    """
    if call.principal.role not in _OPERATOR_ROLES:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="ACCESS_DENIED")


def _any_run(store: RunStore, raw_run_id: str) -> RunRecord:
    """Read any principal's run. Only reachable after :func:`_require_operator`."""
    run_id = _parse_run_id(raw_run_id)
    try:
        return store.get_run(run_id)
    except RunNotFoundError as exc:
        raise _http_error_for(exc, raw_run_id) from exc


@router.get("/runs/{run_id}")
async def get_run(run_id: str, call: AuthenticatedDep, store: StoreDep) -> AgentRunView:
    """Read-only operator view of one run, with the same projection the owner sees."""
    _require_operator(call)
    return _view_of(store, _any_run(store, run_id))


@router.get("/runs/{run_id}/trace")
async def get_trace(run_id: str, call: AuthenticatedDep, store: StoreDep) -> list[RunEvent]:
    """Read-only operator view of one run's timeline, identical in shape to the owner's trace."""
    _require_operator(call)
    return _timeline(store, _any_run(store, run_id))


@router.get("/metrics", response_model=AgentOperationsMetrics)
async def metrics(call: AuthenticatedDep, store: StoreDep) -> AgentOperationsMetrics:
    _require_operator(call)

    now = datetime.now(UTC)
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    end = start + timedelta(days=1)
    values = store.operations_metrics(started_at=start, before=end)
    denominator = values.terminal_runs
    rate = None if denominator == 0 else values.auto_resolved_runs / denominator
    return AgentOperationsMetrics(
        runs_today=values.total_runs,
        successful_runs_today=values.successful_runs,
        failed_runs_today=values.failed_runs,
        auto_resolution=AutoResolutionMetric(
            numerator=values.auto_resolved_runs,
            denominator=denominator,
            rate=rate,
            definition=(
                "terminal runs completed without approval or support handoff / terminal runs"
            ),
        ),
        window_started_at=start,
        as_of=now,
    )
