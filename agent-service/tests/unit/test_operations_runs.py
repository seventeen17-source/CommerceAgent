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
)
from app.api.operations import get_run, get_trace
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


@pytest.mark.asyncio
@pytest.mark.parametrize("raw_id", ["not-a-uuid", "00000000-0000-4000-8000-000000000000"])
async def test_unknown_or_malformed_run_is_404(raw_id: str) -> None:
    store = OperatorStore(make_record())

    with pytest.raises(HTTPException) as error:
        await get_run(raw_id, call(PrincipalRole.SUPPORT), store)

    assert error.value.status_code == 404
    assert error.value.detail == "RUN_NOT_FOUND"
