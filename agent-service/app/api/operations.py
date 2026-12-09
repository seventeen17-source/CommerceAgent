"""Cross-owner, read-only operator views: aggregate metrics, single-run replay, and the
conversation of a run that was handed to a person.

Every handler checks the role *before* touching the store. A customer request therefore never
loads another principal's run into this process, not even to discard it.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field

from app.agent.state import PrincipalRole, RunStatus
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


class RunConversationTurn(BaseModel):
    """One message the customer sent, in order. Untrusted text, shown as written."""

    model_config = ConfigDict(extra="forbid")

    index: int
    role: str
    text: str


class RunConversationQuestion(BaseModel):
    """One question the run asked, as it was published: a kind and the orders to choose from.

    The run never worded a question itself - the client does, from these same two fields - so
    there is no sentence to return, and composing one here would be inventing a quote.
    """

    model_config = ConfigDict(extra="forbid")

    after_turn: int = Field(serialization_alias="afterTurn")
    kind: str
    candidate_order_ids: list[str] = Field(serialization_alias="candidateOrderIds")


class RunConversation(BaseModel):
    """A handed-off run's conversation, for whoever works its ticket.

    What the customer wrote and what the run asked in between. Nothing the run collected
    (evidence, eligibility) is repeated here. A run stored before questions were recorded has
    turns and no questions.
    """

    model_config = ConfigDict(extra="forbid")

    run_id: str = Field(serialization_alias="runId")
    status: RunStatus
    support_ticket_id: str | None = Field(default=None, serialization_alias="supportTicketId")
    turns: list[RunConversationTurn]
    questions: list[RunConversationQuestion]
    checkpoint_compacted_at: datetime | None = Field(
        default=None, serialization_alias="checkpointCompactedAt"
    )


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


@router.get("/runs/{run_id}/conversation")
async def get_conversation(run_id: str, call: AuthenticatedDep, store: StoreDep) -> RunConversation:
    """What the customer wrote in a run that was handed to a person. SUPPORT only.

    Narrower than the two reads above on both axes, because this is the one operator read that
    returns the customer's own words. The role is the one that works tickets, not every operator;
    and the run must have been handed off, because "an operator may read it" is justified by there
    being a ticket to work, not by the run existing. Anything else is refused as a state conflict
    after the role check, so a caller without the role learns nothing about the run's status.

    A run whose payload retention has reclaimed answers with no turns and the time it happened:
    "the text is gone" is a fact the person holding the ticket needs, not an error.
    """
    if call.principal.role is not PrincipalRole.SUPPORT:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="ACCESS_DENIED")
    record = _any_run(store, run_id)
    if record.status is not RunStatus.ESCALATED:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="CONVERSATION_NOT_AVAILABLE"
        )
    state = record.to_state()
    return RunConversation(
        run_id=str(record.run_id),
        status=record.status,
        support_ticket_id=None if state is None else state.support_ticket_id,
        turns=[]
        if state is None
        else [
            RunConversationTurn(index=turn.index, role=turn.role.value, text=turn.text)
            for turn in state.turns
        ],
        questions=[]
        if state is None
        else [
            RunConversationQuestion(
                after_turn=question.after_turn,
                kind=question.kind,
                candidate_order_ids=list(question.candidate_order_ids),
            )
            for question in state.questions_asked
        ],
        checkpoint_compacted_at=record.checkpoint_compacted_at,
    )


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
