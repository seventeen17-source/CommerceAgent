from datetime import datetime

import pytest
from fastapi import HTTPException
from pydantic import SecretStr

from app.agent.state import PrincipalContext, PrincipalRole
from app.api.operations import metrics
from app.clients.auth import AuthContext
from app.security.dependencies import AuthenticatedCall
from app.trace.store import OperationsRunMetrics, RunStore


class MetricsStore(RunStore):
    def operations_metrics(self, *, started_at: datetime, before: datetime) -> OperationsRunMetrics:
        assert started_at < before
        return OperationsRunMetrics(12, 8, 2, 6, 10)


def call(role: PrincipalRole) -> AuthenticatedCall:
    return AuthenticatedCall(
        auth=AuthContext(token=SecretStr("test-token")),
        principal=PrincipalContext(user_id="operator-001", role=role),
    )


@pytest.mark.asyncio
async def test_metrics_returns_ratio_parts_and_definition() -> None:
    result = await metrics(call(PrincipalRole.APPROVER), MetricsStore())

    assert result.runs_today == 12
    assert result.successful_runs_today == 8
    assert result.failed_runs_today == 2
    assert result.auto_resolution.numerator == 6
    assert result.auto_resolution.denominator == 10
    assert result.auto_resolution.rate == 0.6
    assert result.auto_resolution.definition


@pytest.mark.asyncio
async def test_customer_cannot_read_cross_owner_metrics() -> None:
    with pytest.raises(HTTPException) as error:
        await metrics(call(PrincipalRole.CUSTOMER), MetricsStore())

    assert error.value.status_code == 403
    assert error.value.detail == "ACCESS_DENIED"
