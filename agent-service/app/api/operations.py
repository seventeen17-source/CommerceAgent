"""Cross-owner aggregate metrics for the authenticated operator dashboard."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict

from app.agent.state import PrincipalRole
from app.security.dependencies import AuthenticatedCall, authenticate, get_run_store

if TYPE_CHECKING:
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


@router.get("/metrics", response_model=AgentOperationsMetrics)
async def metrics(call: AuthenticatedDep, store: StoreDep) -> AgentOperationsMetrics:
    if call.principal.role not in {PrincipalRole.APPROVER, PrincipalRole.SUPPORT}:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="ACCESS_DENIED")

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
