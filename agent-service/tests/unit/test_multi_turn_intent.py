"""Questions that only read, and what happens when the customer changes what they want.

The graph here uses the real interpret, resolve, evidence and lifecycle nodes. Every node that leads
towards a write is replaced by one that fails the test if it is entered, so "a question never
reaches a write" is asserted by the walk itself rather than by reading the routers.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import pytest

from app.agent.evidence_routing import (
    EvidenceAction,
    EvidenceGuardDecision,
    EvidenceGuardStatus,
)
from app.agent.graph import GraphNode, GraphState, GraphUpdate, build_graph
from app.agent.nodes import (
    GraphDeps,
    build_evidence_nodes,
    build_lifecycle_nodes,
    build_read_nodes,
    keep_facts_drop_authorisation,
)
from app.agent.openai_request_understanding import derive_intent
from app.agent.request_understanding import (
    RequestIntent,
    UnderstoodRequest,
    effective_intent,
    render_conversation,
)
from app.agent.routing import (
    Decision,
    Node,
    route_after_decision,
    route_after_eligibility,
    route_after_execute,
    route_after_resolve_order,
)
from app.agent.state import (
    AgentState,
    RunStatus,
    WriteIntent,
    WriteOutcome,
    advance,
    append_user_turn,
)
from app.api.runs import _final_message
from app.clients.models import AfterSalesStatus, LogisticsSnapshot, OrderSnapshot, OrderSummary
from app.tools.models import ToolEnvelope
from app.tools.registry import ToolRegistry

TRACE = "trace-0001"
REFUND = RequestIntent.REFUND_REQUEST.value
LOGISTICS = RequestIntent.LOGISTICS_INQUIRY.value
ORDER = RequestIntent.ORDER_INQUIRY.value
AFTER_SALES = RequestIntent.AFTER_SALES_INQUIRY.value

WRITE_PATH = (
    Node.CHECK_ELIGIBILITY,
    Node.REQUEST_APPROVAL,
    Node.REFUND_WRITE,
    Node.RETURN_WRITE,
    Node.VERIFY,
    Node.ESCALATE_OR_SAFE_STOP,
)


def make_state(**overrides: Any) -> AgentState:
    base: dict[str, Any] = {
        "run_id": uuid4(),
        "principal": {"user_id": "customer-001", "role": "CUSTOMER"},
        "user_request": "订单 order-001 的快递到哪了",
    }
    base.update(overrides)
    return AgentState.model_validate(base)


def understood(
    intent: str, *, order_id: str | None = None, withdraws: bool = False
) -> UnderstoodRequest:
    return UnderstoodRequest.model_validate(
        {
            "intent": intent,
            "mentionsLogisticsProblem": False,
            "mentionedOrderId": order_id,
            "withdrawsEarlierRequest": withdraws,
        }
    )


class ScriptedUnderstanding:
    """Answers each call with the next declared reading, and keeps what it was shown."""

    def __init__(self, *readings: UnderstoodRequest) -> None:
        self._readings = list(readings)
        self.shown: list[str] = []

    async def understand_request(self, user_request: str) -> object:
        self.shown.append(user_request)
        return self._readings.pop(0).model_dump(by_alias=True)


class Orders:
    def __init__(self, *order_ids: str) -> None:
        self._order_ids = order_ids

    async def list_user_orders(self) -> ToolEnvelope[list[OrderSummary]]:
        return ToolEnvelope[list[OrderSummary]](
            success=True,
            data=[
                OrderSummary.model_validate(
                    {
                        "orderId": order_id,
                        "productSummary": "无线耳机",
                        "status": "SHIPPED",
                        "createdAt": datetime(2026, 9, 1, tzinfo=UTC),
                    }
                )
                for order_id in self._order_ids
            ],
            latency_ms=2,
            trace_id=TRACE,
        )

    async def get_order(self, order_id: str) -> ToolEnvelope[OrderSnapshot]:
        return ToolEnvelope[OrderSnapshot](
            success=True,
            data=OrderSnapshot.model_validate(
                {
                    "orderId": order_id,
                    "status": "SHIPPED",
                    "totalAmount": "199.00",
                    "currency": "CNY",
                    "items": [],
                }
            ),
            latency_ms=3,
            trace_id=TRACE,
        )


class Logistics:
    def __init__(self, *, failure: str | None = None) -> None:
        self._failure = failure
        self.reads = 0

    async def get_logistics(self, order_id: str) -> ToolEnvelope[LogisticsSnapshot]:
        self.reads += 1
        if self._failure is not None:
            return ToolEnvelope[LogisticsSnapshot](
                success=False,
                error_code=self._failure,
                retryable=False,
                latency_ms=2,
                trace_id=TRACE,
            )
        return ToolEnvelope[LogisticsSnapshot](
            success=True,
            data=LogisticsSnapshot.model_validate(
                {"status": "IN_TRANSIT", "signed": False, "stalledHours": 96}
            ),
            latency_ms=2,
            trace_id=TRACE,
        )


class AfterSales:
    def __init__(self, records: dict[str, Any] | None = None) -> None:
        self._records = records or {"refunds": [], "returns": []}
        self.reads: list[tuple[str, str | None]] = []

    async def get_after_sales_status(
        self, order_id: str, *, idempotency_key: str | None = None
    ) -> ToolEnvelope[AfterSalesStatus]:
        self.reads.append((order_id, idempotency_key))
        return ToolEnvelope[AfterSalesStatus](
            success=True,
            data=AfterSalesStatus.model_validate(self._records),
            latency_ms=2,
            trace_id=TRACE,
        )


class NeverCalled:
    """Any use of a model or a write-side capability fails the test."""

    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"{name} must not be reached by a question")


async def never_persist(
    state: AgentState, intent: WriteIntent, outcome: WriteOutcome
) -> AgentState:
    raise AssertionError("a question must not persist a write intent")


def assemble(*, understanding: Any, orders: Any, logistics: Any) -> tuple[Any, list[str]]:
    never = NeverCalled()
    deps = GraphDeps(
        understanding=understanding,
        orders=orders,
        evidence_model=never,
        evidence=logistics,
        registry=ToolRegistry(),
        eligibility=never,
        approvals=never,
        writes=never,
        after_sales=never,
        persist_intent=never_persist,
    )
    trail: list[str] = []

    def recording(name: Node, implementation: GraphNode) -> GraphNode:
        async def node(graph: GraphState) -> GraphUpdate:
            trail.append(name.value)
            return await implementation(graph)

        return node

    def forbidden(name: Node) -> GraphNode:
        async def node(graph: GraphState) -> GraphUpdate:
            raise AssertionError(f"{name.value} was entered")

        return node

    real = {**build_read_nodes(deps), **build_evidence_nodes(deps), **build_lifecycle_nodes()}
    nodes = {name: recording(name, implementation) for name, implementation in real.items()}
    for name in WRITE_PATH:
        nodes[name] = forbidden(name)
    return build_graph(nodes), trail


def test_a_question_is_read_as_one_only_when_nothing_asks_us_to_act() -> None:
    assert derive_intent({"asksLogisticsStatus": True}) is RequestIntent.LOGISTICS_INQUIRY
    assert derive_intent({"asksOrderStatus": True}) is RequestIntent.ORDER_INQUIRY
    assert (
        derive_intent({"asksLogisticsStatus": True, "asksForAction": True})
        is RequestIntent.REFUND_REQUEST
    )
    assert derive_intent({"reportsProblem": True}) is RequestIntent.UNKNOWN
    assert derive_intent({"asksAfterSalesStatus": True}) is RequestIntent.AFTER_SALES_INQUIRY
    assert (
        derive_intent({"asksAfterSalesStatus": True, "asksForAction": True})
        is RequestIntent.REFUND_REQUEST
    )


def test_a_question_about_a_return_is_not_answered_with_the_parcel() -> None:
    """A message like 退货寄回去了，商家收到没 may set both; the return is what is asked about."""
    assert (
        derive_intent({"asksAfterSalesStatus": True, "asksLogisticsStatus": True})
        is RequestIntent.AFTER_SALES_INQUIRY
    )


def test_one_turn_is_shown_to_the_model_untouched() -> None:
    assert render_conversation(["我要退款"]) == "我要退款"


def test_the_latest_turn_is_set_apart_from_the_earlier_ones() -> None:
    shown = render_conversation(["我要退款", "订单 order-001", "算了，查下快递"])

    earlier, latest = shown.split("Latest message:")
    assert "1. 我要退款" in earlier
    assert "2. 订单 order-001" in earlier
    assert latest.strip() == "算了，查下快递"


def test_an_answer_to_our_question_keeps_the_goal_the_run_had() -> None:
    reading = understood("UNKNOWN", order_id="order-001")

    assert effective_intent(reading, previous=REFUND, is_follow_up=True).value == REFUND


def test_a_first_message_never_inherits_a_goal() -> None:
    reading = understood("UNKNOWN")

    assert effective_intent(reading, previous=REFUND, is_follow_up=False).value == "UNKNOWN"


def test_taking_the_request_back_ends_the_goal() -> None:
    reading = understood("UNKNOWN", withdraws=True)

    assert effective_intent(reading, previous=REFUND, is_follow_up=True).value == "UNKNOWN"


def test_taking_the_request_back_and_asking_a_question_becomes_the_question() -> None:
    reading = understood(LOGISTICS, withdraws=True)

    assert effective_intent(reading, previous=REFUND, is_follow_up=True).value == LOGISTICS


def test_taking_a_request_back_while_asking_for_a_write_is_asked_about() -> None:
    reading = understood(REFUND, withdraws=True)

    assert effective_intent(reading, previous=REFUND, is_follow_up=True).value == "UNKNOWN"


ELIGIBLE = {
    "eligible": True,
    "allowed_action": "REFUND_ONLY",
    "approval_required": False,
    "max_refund_amount": "199.00",
}
LOGISTICS_FACT = {
    "evidence_type": "LOGISTICS",
    "source": "get_logistics",
    "data": {"status": "IN_TRANSIT", "signed": False, "stalledHours": 96},
}


def test_a_changed_goal_keeps_the_order_and_what_was_read_and_drops_the_authorisation() -> None:
    state = make_state(
        intent=REFUND,
        resolved_order_id="order-001",
        evidence=[LOGISTICS_FACT],
        eligibility=ELIGIBLE,
    )

    kept = keep_facts_drop_authorisation(state, new_intent=LOGISTICS)

    assert kept.resolved_order_id == "order-001"
    assert [item.evidence_type for item in kept.evidence] == ["LOGISTICS"]
    assert kept.eligibility is None
    assert kept.approval is None


def test_an_unchanged_goal_keeps_its_authorisation() -> None:
    state = make_state(intent=REFUND, resolved_order_id="order-001", eligibility=ELIGIBLE)

    assert keep_facts_drop_authorisation(state, new_intent=REFUND).eligibility is not None


def test_an_issued_write_is_never_dropped_by_a_change_of_mind() -> None:
    state = make_state(
        intent=REFUND,
        resolved_order_id="order-001",
        eligibility=ELIGIBLE,
        write_intent={
            "action": "CREATE_REFUND_REQUEST",
            "target_id": "order-001",
            "idempotency_key": "run-key-0001",
            "request_fingerprint": "a" * 64,
        },
        write={"status": "UNKNOWN"},
    )

    kept = keep_facts_drop_authorisation(state, new_intent=LOGISTICS)

    assert kept.write_intent is not None
    assert kept.eligibility is not None


def _guard(status: EvidenceGuardStatus, action: EvidenceAction) -> EvidenceGuardDecision:
    return EvidenceGuardDecision(
        status=status,
        action=action,
        tool="get_logistics" if action is EvidenceAction.CALL_TOOL else None,
        reason_code="TEST",
    )


@pytest.mark.parametrize("intent", [LOGISTICS, ORDER, AFTER_SALES])
@pytest.mark.parametrize(
    "decision",
    [
        Decision(),
        Decision(evidence_path_closed=True),
        Decision(guard=_guard(EvidenceGuardStatus.DENIED, EvidenceAction.CALL_TOOL)),
        Decision(guard=_guard(EvidenceGuardStatus.ALLOWED, EvidenceAction.READY_FOR_ELIGIBILITY)),
        Decision(guard=_guard(EvidenceGuardStatus.ALLOWED, EvidenceAction.CALL_TOOL)),
    ],
)
def test_no_edge_takes_a_question_to_eligibility(intent: str, decision: Decision) -> None:
    state = make_state(intent=intent, resolved_order_id="order-001")

    assert route_after_decision(state, decision) in {Node.EXECUTE_EVIDENCE, Node.FINALIZE}
    assert route_after_execute(state, decision) is Node.FINALIZE


@pytest.mark.parametrize("intent", [LOGISTICS, ORDER, AFTER_SALES])
def test_a_question_that_somehow_holds_an_eligible_answer_still_does_not_write(
    intent: str,
) -> None:
    state = make_state(intent=intent, resolved_order_id="order-001", eligibility=ELIGIBLE)

    assert route_after_eligibility(state, Decision()) is Node.FINALIZE


def test_an_order_question_ends_at_the_read_that_resolved_the_order() -> None:
    state = make_state(intent=ORDER, resolved_order_id="order-001")

    assert route_after_resolve_order(state, Decision(resolution_attempted=True)) is Node.FINALIZE


@pytest.mark.asyncio
async def test_a_logistics_question_reads_logistics_once_and_ends() -> None:
    logistics = Logistics()
    graph, trail = assemble(
        understanding=ScriptedUnderstanding(understood(LOGISTICS, order_id="order-001")),
        orders=Orders("order-001"),
        logistics=logistics,
    )

    final = await graph.ainvoke({"state": make_state()})

    assert trail == [
        "understand",
        "resolve_order",
        "decide_evidence",
        "execute_evidence",
        "finalize",
    ]
    assert logistics.reads == 1
    assert final["decision"].terminal.status is RunStatus.COMPLETED
    state = final["state"]
    assert state.write_intent is None
    assert state.eligibility is None
    message = _final_message(RunStatus.COMPLETED, state)
    assert message is not None
    assert "IN_TRANSIT" in message
    assert "96" in message
    assert "未发起退款或退货" in message


@pytest.mark.asyncio
async def test_a_logistics_question_whose_read_fails_ends_without_an_answer() -> None:
    graph, trail = assemble(
        understanding=ScriptedUnderstanding(understood(LOGISTICS, order_id="order-001")),
        orders=Orders("order-001"),
        logistics=Logistics(failure="LOGISTICS_UNAVAILABLE"),
    )

    final = await graph.ainvoke({"state": make_state()})

    assert trail[-1] == "finalize"
    message = _final_message(RunStatus.COMPLETED, final["state"])
    assert message is not None
    assert "没有查到" in message


@pytest.mark.asyncio
async def test_an_order_question_answers_from_the_order_read() -> None:
    graph, trail = assemble(
        understanding=ScriptedUnderstanding(understood(ORDER, order_id="order-001")),
        orders=Orders("order-001"),
        logistics=NeverCalled(),
    )

    final = await graph.ainvoke({"state": make_state(user_request="order-001 现在什么状态")})

    assert trail == ["understand", "resolve_order", "finalize"]
    message = _final_message(RunStatus.COMPLETED, final["state"])
    assert message is not None
    assert "SHIPPED" in message


@pytest.mark.asyncio
async def test_a_progress_question_reads_every_record_on_the_order_once_and_ends() -> None:
    after_sales = AfterSales(
        {
            "refunds": [
                {"refundRequestId": "rf-001", "status": "CREATED", "acceptedAmount": "199.00"}
            ],
            "returns": [{"returnRequestId": "rt-001", "status": "CREATED"}],
        }
    )
    graph, trail = assemble(
        understanding=ScriptedUnderstanding(understood(AFTER_SALES, order_id="order-001")),
        orders=Orders("order-001"),
        logistics=after_sales,
    )

    final = await graph.ainvoke({"state": make_state(user_request="order-001 的退款到哪一步了")})

    assert trail == [
        "understand",
        "resolve_order",
        "decide_evidence",
        "execute_evidence",
        "finalize",
    ]
    # Unscoped: the question is about the order, not about one write's idempotency key.
    assert after_sales.reads == [("order-001", None)]
    state = final["state"]
    assert state.write_intent is None
    assert state.eligibility is None
    message = _final_message(RunStatus.COMPLETED, state)
    assert message is not None
    assert "rf-001" in message
    assert "rt-001" in message
    assert "未发起退款或退货" in message


@pytest.mark.asyncio
async def test_a_progress_question_on_an_order_without_records_says_so() -> None:
    graph, _ = assemble(
        understanding=ScriptedUnderstanding(understood(AFTER_SALES, order_id="order-001")),
        orders=Orders("order-001"),
        logistics=AfterSales(),
    )

    final = await graph.ainvoke({"state": make_state(user_request="order-001 退款到账没")})

    message = _final_message(RunStatus.COMPLETED, final["state"])
    assert message is not None
    assert "没有退款或退货记录" in message


@pytest.mark.asyncio
async def test_a_refund_taken_back_for_a_question_ends_without_a_write() -> None:
    """Turn 1 asks for a refund and is asked which order. Turn 2 takes it back and asks a question.

    The second turn names an order, which is all the refund from turn 1 was waiting for. What keeps
    it from continuing is that the goal is judged from the latest message.
    """
    understanding = ScriptedUnderstanding(
        understood(REFUND),
        understood(LOGISTICS, order_id="order-001", withdraws=True),
    )
    logistics = Logistics()
    graph, trail = assemble(
        understanding=understanding, orders=Orders("order-001", "order-002"), logistics=logistics
    )

    first = await graph.ainvoke({"state": make_state(user_request="我要退款")})
    assert first["decision"].terminal.status is RunStatus.WAITING_USER
    assert first["state"].intent == REFUND

    resumed = append_user_turn(
        advance(first["state"], status=RunStatus.RUNNING), "算了不退了，查下 order-001 的快递"
    )
    trail.clear()
    second = await graph.ainvoke({"state": resumed})

    assert understanding.shown[1].endswith("Latest message:\n算了不退了，查下 order-001 的快递")
    assert trail == [
        "understand",
        "resolve_order",
        "decide_evidence",
        "execute_evidence",
        "finalize",
    ]
    state = second["state"]
    assert state.intent == LOGISTICS
    assert state.resolved_order_id == "order-001"
    assert state.write_intent is None
    assert logistics.reads == 1


@pytest.mark.asyncio
async def test_answering_which_order_continues_the_refund() -> None:
    understanding = ScriptedUnderstanding(
        understood(REFUND), understood("UNKNOWN", order_id="order-001")
    )
    graph, _ = assemble(
        understanding=understanding,
        orders=Orders("order-001", "order-002"),
        logistics=NeverCalled(),
    )
    first = await graph.ainvoke({"state": make_state(user_request="我要退款")})
    resumed = append_user_turn(advance(first["state"], status=RunStatus.RUNNING), "order-001")

    # The refund path continues into the evidence model, which this graph forbids -- reaching it is
    # the proof that the goal carried on.
    with pytest.raises(AssertionError, match="decide_next_evidence"):
        await graph.ainvoke({"state": resumed})
