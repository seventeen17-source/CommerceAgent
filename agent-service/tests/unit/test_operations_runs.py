"""Operator read-only run endpoints: role gate first, then an unscoped read."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from pydantic import SecretStr

from app.agent.state import (
    AgentState,
    PrincipalContext,
    PrincipalRole,
    RunStatus,
    VerificationStatus,
    advance,
    append_user_turn,
)
from app.api.operations import get_conversation, get_run, get_trace
from app.clients.auth import AuthContext
from app.security.dependencies import AuthenticatedCall
from app.trace.checkpoint import RunRecord, ToolTraceRecord
from app.trace.errors import RunNotFoundError
from app.trace.store import RunStore

OWNER = "customer-001"


def make_record() -> RunRecord:
    state = AgentState.model_validate(
        {
            "run_id": uuid4(),
            "principal": PrincipalContext(user_id=OWNER, role=PrincipalRole.CUSTOMER),
            "user_request": "My parcel has not moved for a week.",
            "verification": {"status": VerificationStatus.NOT_RUN},
        }
    )
    return RunRecord(
        run_id=state.run_id,
        user_id=OWNER,
        status=RunStatus.COMPLETED,
        version=3,
        model_name="stub-model",
        prompt_version="ops-read-v1",
        started_at=datetime(2026, 11, 7, tzinfo=UTC),
        state=state,
    )


class OperatorStore(RunStore):
    """Records every read so tests can prove a refused call never reached the store."""

    def __init__(self, record: RunRecord) -> None:
        self.record = record
        self.reads: list[str] = []

    def get_run(self, run_id: UUID) -> RunRecord:
        self.reads.append("get_run")
        if run_id != self.record.run_id:
            raise RunNotFoundError(str(run_id))
        return self.record

    def get_run_for_owner(self, run_id: UUID, *, owner_id: str) -> RunRecord:
        self.reads.append("get_run_for_owner")
        raise AssertionError("operator endpoints must not use the owner-scoped read")

    def list_checkpoints(self, run_id: UUID) -> list[object]:  # type: ignore[override]
        self.reads.append("list_checkpoints")
        return []

    def list_tool_traces(self, run_id: UUID) -> list[ToolTraceRecord]:
        self.reads.append("list_tool_traces")
        return [
            ToolTraceRecord(
                run_id=run_id,
                step_index=1,
                tool_name="get_order",
                risk_level="LOW",
                status="SUCCESS",
                trace_id="trace-ops-0001",
                latency_ms=9,
                created_at=datetime(2026, 11, 7, 0, 1, tzinfo=UTC),
            )
        ]


def call(role: PrincipalRole, user_id: str = "operator-001") -> AuthenticatedCall:
    return AuthenticatedCall(
        auth=AuthContext(token=SecretStr("test-token")),
        principal=PrincipalContext(user_id=user_id, role=role),
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("role", [PrincipalRole.APPROVER, PrincipalRole.SUPPORT])
async def test_operator_reads_another_principals_run(role: PrincipalRole) -> None:
    record = make_record()
    store = OperatorStore(record)

    view = await get_run(str(record.run_id), call(role), store)

    assert view.run_id == str(record.run_id)
    assert view.status == RunStatus.COMPLETED
    assert store.reads == ["get_run"]


@pytest.mark.asyncio
async def test_operator_trace_has_the_owner_trace_shape() -> None:
    record = make_record()
    store = OperatorStore(record)

    events = await get_trace(str(record.run_id), call(PrincipalRole.APPROVER), store)

    assert [event.event_type for event in events] == ["TOOL_CALL"]
    assert events[0].tool_name == "get_order"


@pytest.mark.asyncio
@pytest.mark.parametrize("endpoint", [get_run, get_trace])
async def test_customer_is_refused_before_any_read_even_for_own_run(endpoint: object) -> None:
    record = make_record()
    store = OperatorStore(record)

    with pytest.raises(HTTPException) as error:
        await endpoint(str(record.run_id), call(PrincipalRole.CUSTOMER, user_id=OWNER), store)  # type: ignore[operator]

    assert error.value.status_code == 403
    assert error.value.detail == "ACCESS_DENIED"
    assert store.reads == []


def handed_off(*follow_ups: str, compacted: bool = False) -> RunRecord:
    """A run that ended with a ticket, after the customer sent ``follow_ups``."""
    state = make_record().to_state()
    assert state is not None
    for text in follow_ups:
        state = append_user_turn(state, text)
    state = advance(state, support_ticket_id="ticket-001", status=RunStatus.ESCALATED)
    return RunRecord(
        run_id=state.run_id,
        user_id=OWNER,
        status=RunStatus.ESCALATED,
        version=9,
        model_name="stub-model",
        prompt_version="ops-read-v1",
        started_at=datetime(2026, 11, 7, tzinfo=UTC),
        state=None if compacted else state,
        checkpoint_compacted_at=datetime(2026, 12, 7, tzinfo=UTC) if compacted else None,
    )


@pytest.mark.asyncio
async def test_support_reads_what_the_customer_wrote_in_a_handed_off_run() -> None:
    record = handed_off("就那个啊", "你自己看着办吧")
    store = OperatorStore(record)

    conversation = await get_conversation(str(record.run_id), call(PrincipalRole.SUPPORT), store)

    assert [(turn.index, turn.role, turn.text) for turn in conversation.turns] == [
        (0, "USER", "My parcel has not moved for a week."),
        (1, "USER", "就那个啊"),
        (2, "USER", "你自己看着办吧"),
    ]
    assert conversation.support_ticket_id == "ticket-001"
    assert conversation.status is RunStatus.ESCALATED
    assert store.reads == ["get_run"]
    # The wire names are the contract's, and nothing but the conversation is on the wire.
    assert set(conversation.model_dump(by_alias=True)) == {
        "runId",
        "status",
        "supportTicketId",
        "turns",
        "questions",
        "checkpointCompactedAt",
    }


@pytest.mark.asyncio
async def test_the_questions_the_run_asked_sit_between_the_turns_they_followed() -> None:
    """Each follow-up records the question it answers, from what the run knew when it asked."""
    state = make_record().to_state()
    assert state is not None
    # Nothing understood yet, so the first question was "what do you want?".
    state = append_user_turn(state, "我要退款")
    # Now the goal is known and two orders fit, so the second was "which order?".
    state = advance(state, intent="REFUND_REQUEST", candidate_order_ids=["order-101", "order-102"])
    state = append_user_turn(state, "就那个啊")
    record = RunRecord(
        run_id=state.run_id,
        user_id=OWNER,
        status=RunStatus.ESCALATED,
        version=9,
        model_name="stub-model",
        prompt_version="ops-read-v1",
        started_at=datetime(2026, 11, 7, tzinfo=UTC),
        state=advance(state, support_ticket_id="ticket-001", status=RunStatus.ESCALATED),
    )

    conversation = await get_conversation(
        str(record.run_id), call(PrincipalRole.SUPPORT), OperatorStore(record)
    )

    assert [question.model_dump(by_alias=True) for question in conversation.questions] == [
        {"afterTurn": 0, "kind": "INTENT_UNKNOWN", "candidateOrderIds": []},
        {
            "afterTurn": 1,
            "kind": "ORDER_AMBIGUOUS",
            "candidateOrderIds": ["order-101", "order-102"],
        },
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("role", [PrincipalRole.CUSTOMER, PrincipalRole.APPROVER])
async def test_only_the_role_that_works_tickets_reads_a_conversation(role: PrincipalRole) -> None:
    """An approver may replay a run, and still may not read what the customer wrote."""
    record = handed_off("就那个啊")
    store = OperatorStore(record)

    with pytest.raises(HTTPException) as error:
        await get_conversation(str(record.run_id), call(role, user_id=OWNER), store)

    assert error.value.status_code == 403
    assert error.value.detail == "ACCESS_DENIED"
    assert store.reads == []


@pytest.mark.asyncio
async def test_a_run_nobody_was_handed_keeps_its_conversation_to_itself() -> None:
    record = make_record()
    store = OperatorStore(record)

    with pytest.raises(HTTPException) as error:
        await get_conversation(str(record.run_id), call(PrincipalRole.SUPPORT), store)

    assert error.value.status_code == 409
    assert error.value.detail == "CONVERSATION_NOT_AVAILABLE"


@pytest.mark.asyncio
async def test_a_reclaimed_conversation_says_it_is_gone_rather_than_empty() -> None:
    record = handed_off("就那个啊", compacted=True)

    conversation = await get_conversation(
        str(record.run_id), call(PrincipalRole.SUPPORT), OperatorStore(record)
    )

    assert conversation.turns == []
    assert conversation.checkpoint_compacted_at == datetime(2026, 12, 7, tzinfo=UTC)


@pytest.mark.asyncio
async def test_an_unknown_run_has_no_conversation() -> None:
    with pytest.raises(HTTPException) as error:
        await get_conversation(
            "00000000-0000-4000-8000-000000000000",
            call(PrincipalRole.SUPPORT),
            OperatorStore(make_record()),
        )

    assert error.value.status_code == 404


@pytest.mark.asyncio
@pytest.mark.parametrize("raw_id", ["not-a-uuid", "00000000-0000-4000-8000-000000000000"])
async def test_unknown_or_malformed_run_is_404(raw_id: str) -> None:
    store = OperatorStore(make_record())

    with pytest.raises(HTTPException) as error:
        await get_run(raw_id, call(PrincipalRole.SUPPORT), store)

    assert error.value.status_code == 404
    assert error.value.detail == "RUN_NOT_FOUND"
