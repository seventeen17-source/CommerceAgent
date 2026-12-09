"""Unit tests for placing a model call in its run: which step, and how much conversation it saw.

The recorder is bound when the graph is built, before any step exists, so the step has to be
declared by the node at the moment it calls the model. These tests pin that the declaration is
visible exactly while the call is in flight, carries the node's own step, and is gone afterwards.
"""

from __future__ import annotations

from typing import Any
from uuid import uuid4

import pytest

from app.agent.compression import CompressionBudget
from app.agent.nodes import GraphDeps, build_evidence_nodes, build_read_nodes
from app.agent.order_resolution import OrderResolution, OrderResolutionStatus
from app.agent.request_understanding import UnderstoodRequest
from app.agent.routing import Node
from app.agent.runtime import RunSession
from app.agent.state import AgentState, WriteIntent, WriteOutcome, append_user_turn
from app.clients.models import OrderSnapshot
from app.llm.usage import (
    LlmCallSite,
    LlmUsage,
    LlmUsageSource,
    current_llm_call_site,
    llm_call_site,
)
from app.tools.registry import ToolRegistry


class SiteSeeingModel:
    """Stands in for both model adapters and notes the call site each call was made under."""

    def __init__(self, answer: dict[str, Any]) -> None:
        self._answer = answer
        self.sites: list[LlmCallSite | None] = []

    async def understand_request(self, user_request: str) -> object:
        self.sites.append(current_llm_call_site())
        return self._answer

    async def decide_next_evidence(self, context: object) -> object:
        self.sites.append(current_llm_call_site())
        return self._answer


async def _unused_persist(
    state: AgentState, intent: WriteIntent, outcome: WriteOutcome
) -> AgentState:
    raise AssertionError("no write intent may be persisted in this test")


def make_deps(model: Any, compression: CompressionBudget | None = None) -> GraphDeps:
    unused: Any = object()
    return GraphDeps(
        understanding=model,
        orders=unused,
        evidence_model=model,
        evidence=unused,
        registry=ToolRegistry(),
        eligibility=unused,
        approvals=unused,
        writes=unused,
        after_sales=unused,
        persist_intent=_unused_persist,
        compression=compression,
    )


def make_state(**overrides: Any) -> AgentState:
    base: dict[str, Any] = {
        "run_id": uuid4(),
        "principal": {"user_id": "customer-001", "role": "CUSTOMER"},
        "user_request": "我要退订单 order-001 的耳机",
    }
    base.update(overrides)
    return AgentState.model_validate(base)


UNDERSTOOD: dict[str, Any] = {
    "intent": "REFUND_REQUEST",
    "mentions_logistics_problem": True,
    "mentioned_order_id": "order-001",
}


class TestCallSiteScope:
    def test_no_site_is_declared_outside_a_block(self) -> None:
        assert current_llm_call_site() is None

    def test_the_site_is_visible_inside_the_block_and_gone_after_it(self) -> None:
        site = LlmCallSite(step_index=3)

        with llm_call_site(site):
            assert current_llm_call_site() is site

        assert current_llm_call_site() is None

    def test_a_failed_call_does_not_leave_its_site_behind(self) -> None:
        """Otherwise the next call made outside any block would be filed under this step."""
        with pytest.raises(RuntimeError), llm_call_site(LlmCallSite(step_index=3)):
            raise RuntimeError("the model call failed")

        assert current_llm_call_site() is None


class TestNodesDeclareTheirStep:
    @pytest.mark.asyncio
    async def test_understanding_declares_the_step_it_just_spent_and_every_turn_shown(
        self,
    ) -> None:
        model = SiteSeeingModel(UNDERSTOOD)
        state = append_user_turn(make_state(step_count=4, max_steps=20), "怎么还没处理")

        update = await build_read_nodes(make_deps(model))[Node.UNDERSTAND]({"state": state})

        assert update["state"].step_count == 5
        assert model.sites == [LlmCallSite(step_index=5, turns_shown=2, turns_omitted=0)]
        assert current_llm_call_site() is None

    @pytest.mark.asyncio
    async def test_understanding_reports_the_turns_compression_left_out(self) -> None:
        model = SiteSeeingModel(UNDERSTOOD)
        state = append_user_turn(make_state(), "怎么还没处理")
        tight = CompressionBudget(max_context_tokens=1, keep_recent_turns=1)

        await build_read_nodes(make_deps(model, tight))[Node.UNDERSTAND]({"state": state})

        assert model.sites == [LlmCallSite(step_index=1, turns_shown=1, turns_omitted=1)]

    @pytest.mark.asyncio
    async def test_evidence_routing_declares_its_step_and_no_turn_counts(self) -> None:
        model = SiteSeeingModel(
            {"action": "CALL_TOOL", "tool": "get_logistics", "reasonCode": "NEED_LOGISTICS_STATE"}
        )
        order = OrderSnapshot.model_validate(
            {
                "orderId": "order-001",
                "status": "SHIPPED",
                "totalAmount": "199.00",
                "currency": "CNY",
                "items": [],
            }
        )
        state = make_state(intent="REFUND_REQUEST", resolved_order_id="order-001", step_count=2)

        await build_evidence_nodes(make_deps(model))[Node.DECIDE_EVIDENCE](
            {
                "state": state,
                "understood": UnderstoodRequest.model_validate(UNDERSTOOD),
                "resolution": OrderResolution(
                    status=OrderResolutionStatus.RESOLVED,
                    candidate_order_ids=["order-001"],
                    resolved_order_id="order-001",
                    order=order,
                ),
            }
        )

        assert model.sites == [LlmCallSite(step_index=3)]


class _RecordingStore:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def record_llm_call(self, **kwargs: Any) -> None:
        self.calls.append(kwargs)


class _Record:
    run_id = uuid4()


class TestSessionFilesTheCallUnderTheDeclaredSite:
    USAGE = LlmUsage(model_name="test-model", latency_ms=5, source=LlmUsageSource.UNAVAILABLE)

    def _session(self, store: _RecordingStore) -> RunSession:
        doubles: Any = (store, _Record())
        return RunSession(*doubles)

    def test_a_call_inside_a_block_is_recorded_with_that_site(self) -> None:
        store = _RecordingStore()
        site = LlmCallSite(step_index=7, turns_shown=2, turns_omitted=4)

        with llm_call_site(site):
            self._session(store).record_llm_call(self.USAGE, "REQUEST_UNDERSTANDING")

        assert store.calls[0]["site"] is site
        assert store.calls[0]["purpose"] == "REQUEST_UNDERSTANDING"

    def test_a_call_outside_any_block_is_recorded_without_a_step(self) -> None:
        store = _RecordingStore()

        self._session(store).record_llm_call(self.USAGE, "EVIDENCE_ROUTING")

        assert store.calls[0]["site"] is None
