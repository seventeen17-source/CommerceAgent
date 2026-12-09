"""Execute one guard-approved T030 read Tool and normalize it into Agent evidence."""

from __future__ import annotations

from typing import Any, Protocol

from pydantic import BaseModel, ConfigDict

from app.agent.evidence_routing import EvidenceGuardDecision, EvidenceGuardStatus
from app.agent.state import EvidenceItem, ToolHistoryEntry
from app.agent.tool_tracing import TraceSink, report_tool_call
from app.clients.models import AfterSalesStatus, LogisticsSnapshot
from app.tools.models import ToolEnvelope

__all__ = ["EvidenceExecutionResult", "EvidenceReadTools", "execute_read_evidence"]


class EvidenceReadTools(Protocol):
    """The read capabilities the evidence stage may execute after the guard allows them."""

    async def get_logistics(self, order_id: str) -> ToolEnvelope[LogisticsSnapshot]:
        """Read authoritative logistics facts for an already-resolved order."""
        ...

    async def get_after_sales_status(
        self,
        order_id: str,
        *,
        idempotency_key: str | None = None,
    ) -> ToolEnvelope[AfterSalesStatus]:
        """Read the authoritative refund and return records of an already-resolved order."""
        ...


class EvidenceExecutionResult(BaseModel):
    """One observable Tool execution plus optional authoritative evidence."""

    model_config = ConfigDict(extra="forbid")

    evidence: EvidenceItem | None = None
    history: ToolHistoryEntry


async def execute_read_evidence(
    decision: EvidenceGuardDecision,
    *,
    resolved_order_id: str,
    step_index: int,
    tools: EvidenceReadTools,
    record_trace: TraceSink | None = None,
) -> EvidenceExecutionResult:
    """Execute exactly one guard-approved read and preserve success/failure trace facts."""
    if decision.status is not EvidenceGuardStatus.ALLOWED:
        raise ValueError("evidence execution requires an ALLOWED guard decision")

    result: ToolEnvelope[Any]
    if decision.tool == "get_logistics":
        result = await tools.get_logistics(resolved_order_id)
    elif decision.tool == "get_after_sales_status":
        # Unscoped on purpose: the question is about every record on the order. Write recovery
        # scopes this read to one idempotency key, and it does not come through here.
        result = await tools.get_after_sales_status(resolved_order_id)
    else:
        raise ValueError(f"{decision.tool} is not executable in the evidence stage")
    tool_name = decision.tool

    history = ToolHistoryEntry(
        step_index=step_index,
        tool_name=tool_name,
        success=result.success,
        error_code=result.error_code,
        retryable=result.retryable,
        trace_id=result.trace_id,
    )
    report_tool_call(
        record_trace,
        step_index=step_index,
        tool_name=tool_name,
        envelope=result,
        input_summary={"orderId": resolved_order_id},
    )

    if not result.success:
        return EvidenceExecutionResult(history=history)
    if result.data is None:
        raise ValueError(f"successful {tool_name} Tool result is missing data")

    evidence = EvidenceItem(
        evidence_type="AFTER_SALES" if tool_name == "get_after_sales_status" else "LOGISTICS",
        source=tool_name,
        data=result.data.model_dump(by_alias=True, mode="json"),
    )
    return EvidenceExecutionResult(evidence=evidence, history=history)
