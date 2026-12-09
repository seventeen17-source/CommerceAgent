"""A run that has asked as often as it may hands the customer to a person instead of asking again.

The walks use the real interpret, resolve and lifecycle nodes over a compiled graph, with a scripted
model and a recording ticket tool. Every node on the way to a refund or return fails the test if it
is entered: a handoff must never be reached by way of a write, or lead to one.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import pytest

from app.agent.graph import GraphNode, GraphState, GraphUpdate, build_graph
from app.agent.nodes import GraphDeps, build_lifecycle_nodes, build_read_nodes
from app.agent.openai_request_understanding import OpenAICompatibleRequestUnderstandingModel
from app.agent.request_understanding import RequestIntent, understand_request
from app.agent.routing import (
    Node,
    SafeStopReason,
    ask_or_hand_off,
    clarification_handoff_due,
    clarifications_asked,
    conversation_handoff_reason,
    follow_ups_without_progress,
    route_after_resolve_order,
    route_after_understand,
    terminal_decision_for,
)
from app.agent.state import (
    AgentState,
    RunStatus,
    WriteIntent,
    WriteOutcome,
    advance,
    append_user_turn,
    clarification_gap,
    grant_turn_budget,
)
from app.api.runs import _final_message
from app.clients.models import OrderSnapshot, OrderSummary, TicketResult
from app.tools.models import ToolEnvelope
from app.tools.registry import ToolRegistry

TRACE = "trace-0001"
BEYOND_ASKING = (
    Node.DECIDE_EVIDENCE,
    Node.EXECUTE_EVIDENCE,
    Node.CHECK_ELIGIBILITY,
    Node.REQUEST_APPROVAL,
    Node.REFUND_WRITE,
    Node.RETURN_WRITE,
    Node.VERIFY,
)


def make_state(**overrides: Any) -> AgentState:
    base: dict[str, Any] = {
        "run_id": uuid4(),
        "principal": {"user_id": "customer-001", "role": "CUSTOMER"},
        "user_request": "帮我退了",
    }
    base.update(overrides)
    return AgentState.model_validate(base)


def reading(
    intent: str, *, order_id: str | None = None, asks_for_human: bool = False
) -> dict[str, Any]:
    return {
        "intent": intent,
        "mentionsLogisticsProblem": False,
        "mentionedOrderId": order_id,
        "asksForHuman": asks_for_human,
    }


class ScriptedUnderstanding:
    def __init__(self, *readings: dict[str, Any]) -> None:
        self._readings = list(readings)
        self.calls = 0

    async def understand_request(self, user_request: str) -> object:
        self.calls += 1
        return self._readings.pop(0)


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


class Tickets:
    def __init__(self, envelope: ToolEnvelope[TicketResult] | None = None) -> None:
        self.envelope = envelope or ToolEnvelope[TicketResult](
            success=True,
            data=TicketResult(ticketId="ticket-001", status="OPEN"),
            latencyMs=4,
            traceId="java-ticket-trace",
        )
        self.calls: list[dict[str, Any]] = []

    async def create_support_ticket(self, **kwargs: Any) -> ToolEnvelope[TicketResult]:
        self.calls.append(kwargs)
        return self.envelope


class NeverCalled:
    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"{name} must not be reached on the way to a handoff")


async def never_persist(
    state: AgentState, intent: WriteIntent, outcome: WriteOutcome
) -> AgentState:
    raise AssertionError("a handoff must not persist a write intent")


def assemble(understanding: Any, orders: Any, tickets: Tickets | None) -> tuple[Any, list[str]]:
    never = NeverCalled()
    deps = GraphDeps(
        understanding=understanding,
        orders=orders,
        evidence_model=never,
        evidence=never,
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

    real = {**build_read_nodes(deps), **build_lifecycle_nodes(tickets)}
    nodes = {name: recording(name, implementation) for name, implementation in real.items()}
    for name in BEYOND_ASKING:
        nodes[name] = forbidden(name)
    return build_graph(nodes), trail


async def converse(graph: Any, state: AgentState, *follow_ups: str) -> list[dict[str, Any]]:
    """Walk the opening message and each follow-up the way the API does between invocations."""
    results = [await graph.ainvoke({"state": state})]
    for text in follow_ups:
        previous = results[-1]
        assert previous["decision"].terminal.status is RunStatus.WAITING_USER
        resumed = grant_turn_budget(
            append_user_turn(advance(previous["state"], status=RunStatus.RUNNING), text),
            per_turn=12,
            run_total=60,
        )
        results.append(await graph.ainvoke({"state": resumed}))
    return results


NO_GOAL: dict[str, Any] = {"intent": "UNKNOWN"}
WRONG_CLUE: dict[str, Any] = {
    "intent": "REFUND_REQUEST",
    "candidate_order_ids": ["order-101"],
    "clue_matched_nothing": True,
}
FOUND: dict[str, Any] = {
    "intent": "REFUND_REQUEST",
    "candidate_order_ids": ["order-101"],
    "clue_matched_nothing": False,
    "resolved_order_id": "order-101",
}


def choosing_between(count: int) -> dict[str, Any]:
    return {
        "intent": "REFUND_REQUEST",
        "candidate_order_ids": [f"order-{101 + number}" for number in range(count)],
        "clue_matched_nothing": False,
    }


def conversation(*known_after_each_turn: dict[str, Any], **settings: Any) -> AgentState:
    """A run as it stands after its latest turn, given what it knew after every turn so far.

    Follow-ups enter through ``append_user_turn``, as they do in the API, so the bookkeeping under
    test is the real one.
    """
    opening, *rest = known_after_each_turn
    state = advance(make_state(**settings), **opening)
    for number, known in enumerate(rest):
        state = advance(append_user_turn(state, f"回答 {number + 1}"), **known)
    return state


def test_every_follow_up_answers_exactly_one_question() -> None:
    assert clarifications_asked(make_state()) == 0
    assert clarifications_asked(conversation(NO_GOAL, NO_GOAL, NO_GOAL)) == 2


def test_the_undecided_intent_is_spelled_the_way_understanding_spells_it() -> None:
    """``state`` cannot import the enum, so its copy of the value is pinned here."""
    assert clarification_gap(make_state(intent=RequestIntent.UNKNOWN.value)) == clarification_gap(
        make_state()
    )


def test_the_gap_shrinks_as_the_run_gets_closer_to_an_order() -> None:
    gaps = [
        clarification_gap(conversation(known))
        for known in (NO_GOAL, WRONG_CLUE, choosing_between(5), choosing_between(2), FOUND)
    ]

    assert gaps == sorted(gaps, reverse=True)
    assert len(set(gaps)) == len(gaps)
    assert gaps[-1] == 0


def test_the_opening_message_is_never_an_unanswered_question() -> None:
    assert follow_ups_without_progress(conversation(NO_GOAL, max_clarifications=1)) == 0
    assert ask_or_hand_off(conversation(NO_GOAL, max_clarifications=1)) is Node.WAITING_USER


def test_three_follow_ups_in_a_row_that_narrow_nothing_hand_off() -> None:
    two = conversation(choosing_between(2), choosing_between(2), choosing_between(2))
    three = conversation(*[choosing_between(2)] * 4)

    assert follow_ups_without_progress(two) == 2
    assert ask_or_hand_off(two) is Node.WAITING_USER
    assert follow_ups_without_progress(three) == 3
    assert ask_or_hand_off(three) is Node.ESCALATE_OR_SAFE_STOP


def test_a_customer_who_keeps_narrowing_it_down_is_not_handed_off() -> None:
    """Three questions, each answered with something useful: the old total would have given up."""
    narrowing = conversation(NO_GOAL, choosing_between(5), choosing_between(3), choosing_between(2))

    assert clarifications_asked(narrowing) == 3
    assert follow_ups_without_progress(narrowing) == 0
    assert route_after_resolve_order(narrowing) is Node.WAITING_USER


def test_progress_starts_the_count_again() -> None:
    state = conversation(
        NO_GOAL, NO_GOAL, NO_GOAL, choosing_between(3), choosing_between(3), choosing_between(3)
    )

    assert follow_ups_without_progress(state) == 2
    assert ask_or_hand_off(state) is Node.WAITING_USER


def test_moving_further_away_is_not_progress() -> None:
    state = conversation(choosing_between(2), choosing_between(4), WRONG_CLUE, WRONG_CLUE)

    assert follow_ups_without_progress(state) == 3


def test_steady_progress_still_ends_at_the_total() -> None:
    """One order fewer every turn never stalls, so the total is what stops it."""
    steps = [NO_GOAL, WRONG_CLUE, *(choosing_between(count) for count in (8, 7, 6, 5, 4))]

    assert ask_or_hand_off(conversation(*steps[:6])) is Node.WAITING_USER
    assert follow_ups_without_progress(conversation(*steps)) == 0
    assert ask_or_hand_off(conversation(*steps)) is Node.ESCALATE_OR_SAFE_STOP


def test_both_limits_are_the_runs_own() -> None:
    assert (
        ask_or_hand_off(conversation(NO_GOAL, NO_GOAL, max_clarifications=1))
        is Node.ESCALATE_OR_SAFE_STOP
    )
    assert ask_or_hand_off(conversation(*[NO_GOAL] * 5, max_clarifications=5)) is Node.WAITING_USER
    assert (
        ask_or_hand_off(
            conversation(
                NO_GOAL, choosing_between(3), choosing_between(2), max_total_clarifications=2
            )
        )
        is Node.ESCALATE_OR_SAFE_STOP
    )


def test_both_asking_edges_hand_off_once_asking_has_stopped_working() -> None:
    undecided = conversation(*[NO_GOAL] * 4)
    several = conversation(*[choosing_between(2)] * 4)
    wrong_clue = conversation(*[WRONG_CLUE] * 4)

    assert route_after_understand(undecided) is Node.ESCALATE_OR_SAFE_STOP
    assert route_after_resolve_order(several) is Node.ESCALATE_OR_SAFE_STOP
    assert route_after_resolve_order(wrong_clue) is Node.ESCALATE_OR_SAFE_STOP


def test_a_run_that_finally_got_its_answer_is_not_handed_off() -> None:
    """Three wasted questions are not a failure once the next message names the order."""
    answered = conversation(*[choosing_between(2)] * 3, FOUND)

    assert not clarification_handoff_due(answered)
    assert route_after_resolve_order(answered) is Node.DECIDE_EVIDENCE
    assert terminal_decision_for(answered).status is RunStatus.COMPLETED


def test_an_answer_at_the_total_is_still_acted_on() -> None:
    answered = conversation(*[NO_GOAL] * 2, FOUND, max_total_clarifications=2)

    assert not clarification_handoff_due(answered)
    assert route_after_resolve_order(answered) is Node.DECIDE_EVIDENCE


def test_the_safety_budget_still_comes_first() -> None:
    out_of_steps = advance(conversation(*[NO_GOAL] * 4), step_count=12, max_steps=12)

    assert route_after_understand(out_of_steps) is Node.SAFE_STOP


def test_an_old_checkpoint_reads_as_not_having_asked_yet() -> None:
    """A waiting run stored before this existed gets the defaults and a fresh count."""
    payload = conversation(NO_GOAL, NO_GOAL, NO_GOAL).model_dump(mode="json")
    for added in (
        "max_clarifications",
        "max_total_clarifications",
        "gap_when_asked",
        "stalled_follow_ups",
    ):
        del payload[added]

    restored = AgentState.model_validate(payload)

    assert (restored.max_clarifications, restored.max_total_clarifications) == (3, 6)
    assert follow_ups_without_progress(restored) == 0
    assert follow_ups_without_progress(advance(append_user_turn(restored, "嗯"), **NO_GOAL)) == 1


def test_the_count_survives_a_round_trip_through_storage() -> None:
    """What decides a handoff is in the payload, not in the process that asked."""
    stored = conversation(*[choosing_between(2)] * 4).model_dump(mode="json")
    restored = AgentState.model_validate(stored)

    assert clarifications_asked(restored) == 3
    assert follow_ups_without_progress(restored) == 3
    assert ask_or_hand_off(restored) is Node.ESCALATE_OR_SAFE_STOP


@pytest.mark.asyncio
async def test_three_unanswered_questions_then_a_person_takes_over() -> None:
    understanding = ScriptedUnderstanding(
        reading("REFUND_REQUEST"), reading("UNKNOWN"), reading("UNKNOWN"), reading("UNKNOWN")
    )
    tickets = Tickets()
    graph, trail = assemble(understanding, Orders("order-101", "order-102"), tickets)

    results = await converse(graph, make_state(), "就那个啊", "你自己看", "反正就是那个")

    assert [each["decision"].terminal.status for each in results[:3]] == [
        RunStatus.WAITING_USER
    ] * 3
    assert len(tickets.calls) == 1
    final = results[-1]
    assert final["decision"].terminal.status is RunStatus.ESCALATED
    assert final["state"].support_ticket_id == "ticket-001"
    assert trail[-4:] == ["understand", "resolve_order", "escalate_or_safe_stop", "finalize"]
    assert _final_message(RunStatus.ESCALATED, final["state"]) == "已转人工处理。"


@pytest.mark.asyncio
async def test_the_ticket_carries_counts_and_never_the_conversation_or_a_guessed_order() -> None:
    understanding = ScriptedUnderstanding(
        reading("REFUND_REQUEST"), reading("UNKNOWN"), reading("UNKNOWN"), reading("UNKNOWN")
    )
    tickets = Tickets()
    graph, _ = assemble(understanding, Orders("order-101", "order-102"), tickets)
    opening = make_state()

    await converse(graph, opening, "就那个啊", "你自己看", "反正就是那个")

    assert len(tickets.calls) == 1
    call = tickets.calls[0]
    assert call["run_id"] == str(opening.run_id)
    assert call["reason_code"] == "CLARIFICATION_EXHAUSTED"
    # Two candidates and no confirmation: the ticket names neither.
    assert call["order_id"] is None
    summary = json.loads(call["evidence_summary"])
    assert summary == {
        "reasonCode": "CLARIFICATION_EXHAUSTED",
        "clarificationsAsked": 3,
        "followUpsWithoutProgress": 3,
        "customerTurns": 4,
        "intent": "REFUND_REQUEST",
        "candidateOrderCount": 2,
    }
    assert "就那个啊" not in call["evidence_summary"]


@pytest.mark.asyncio
async def test_a_customer_who_never_says_what_they_want_is_handed_off_too() -> None:
    understanding = ScriptedUnderstanding(*(reading("UNKNOWN") for _ in range(4)))
    tickets = Tickets()
    graph, trail = assemble(understanding, NeverCalled(), tickets)

    results = await converse(graph, make_state(user_request="在吗"), "嗯", "那个", "你说呢")

    assert results[-1]["decision"].terminal.status is RunStatus.ESCALATED
    assert trail[-3:] == ["understand", "escalate_or_safe_stop", "finalize"]


@pytest.mark.asyncio
async def test_saying_what_they_want_buys_the_customer_more_questions() -> None:
    """Two wasted follow-ups, then the goal: the run keeps asking, and counts again from there."""
    understanding = ScriptedUnderstanding(
        *(reading("UNKNOWN") for _ in range(3)),
        reading("REFUND_REQUEST"),
        *(reading("UNKNOWN") for _ in range(3)),
    )
    tickets = Tickets()
    graph, _ = assemble(understanding, Orders("order-101", "order-102"), tickets)
    opening = make_state(user_request="在吗", max_total_clarifications=20)

    results = await converse(graph, opening, "嗯", "那个", "我要退款", "就那个", "你看着办", "随便")

    assert [each["decision"].terminal.status for each in results] == [
        *[RunStatus.WAITING_USER] * 6,
        RunStatus.ESCALATED,
    ]
    assert len(tickets.calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "envelope",
    [
        ToolEnvelope[TicketResult](
            success=False, errorCode="DEPENDENCY_UNAVAILABLE", retryable=True, latencyMs=1
        ),
        ToolEnvelope[TicketResult](
            success=False, errorCode="WRITE_TIMEOUT_UNKNOWN", retryable=False, latencyMs=1
        ),
        ToolEnvelope[TicketResult](
            success=True, data=TicketResult(ticketId="ticket-x", status="CLOSED"), latencyMs=1
        ),
    ],
)
async def test_without_a_confirmed_ticket_the_run_does_not_claim_a_handoff(
    envelope: ToolEnvelope[TicketResult],
) -> None:
    understanding = ScriptedUnderstanding(*(reading("UNKNOWN") for _ in range(4)))
    graph, _ = assemble(understanding, NeverCalled(), Tickets(envelope))

    results = await converse(graph, make_state(user_request="在吗"), "嗯", "那个", "你说呢")

    terminal = results[-1]["decision"].terminal
    assert terminal.status is RunStatus.SAFE_STOP
    assert terminal.reason is SafeStopReason.CLARIFICATION_EXHAUSTED
    assert results[-1]["state"].support_ticket_id is None
    message = _final_message(
        RunStatus.SAFE_STOP, results[-1]["state"], SafeStopReason.CLARIFICATION_EXHAUSTED.value
    )
    assert message is not None
    assert "人工客服" in message
    assert "未发起退款或退货" in message


@pytest.mark.asyncio
async def test_an_answer_on_the_last_allowed_question_still_goes_ahead() -> None:
    """The third question is answered: the run resolves the order instead of handing off."""
    understanding = ScriptedUnderstanding(
        reading("REFUND_REQUEST"),
        reading("UNKNOWN"),
        reading("UNKNOWN"),
        reading("UNKNOWN", order_id="order-101"),
    )
    tickets = Tickets()
    graph, _ = assemble(understanding, Orders("order-101", "order-102"), tickets)

    # The refund carries on into the evidence stage, which this graph forbids: reaching it is the
    # proof that the answer was acted on.
    with pytest.raises(AssertionError, match="decide_evidence was entered"):
        await converse(graph, make_state(), "就那个啊", "你自己看", "order-101")

    assert tickets.calls == []


# --------------------------------------------------------------------------------------------
# The customer asks for a person
# --------------------------------------------------------------------------------------------


def test_a_customer_who_asks_for_a_person_is_not_asked_anything_else() -> None:
    opening = make_state(intent="UNKNOWN", human_requested=True)
    with_a_goal = make_state(intent="REFUND_REQUEST", human_requested=True)

    assert route_after_understand(opening) is Node.ESCALATE_OR_SAFE_STOP
    assert route_after_understand(with_a_goal) is Node.ESCALATE_OR_SAFE_STOP
    assert conversation_handoff_reason(opening) is SafeStopReason.CUSTOMER_REQUESTED_HUMAN


def test_being_asked_outranks_being_out_of_questions() -> None:
    both = advance(conversation(*[NO_GOAL] * 4), human_requested=True)

    assert conversation_handoff_reason(both) is SafeStopReason.CUSTOMER_REQUESTED_HUMAN
    assert (
        conversation_handoff_reason(conversation(*[NO_GOAL] * 4))
        is SafeStopReason.CLARIFICATION_EXHAUSTED
    )
    assert conversation_handoff_reason(make_state(intent="REFUND_REQUEST")) is None


def test_asking_for_a_person_does_not_get_past_the_step_budget() -> None:
    out_of_steps = make_state(intent="UNKNOWN", human_requested=True, step_count=12, max_steps=12)

    assert route_after_understand(out_of_steps) is Node.SAFE_STOP


@pytest.mark.asyncio
async def test_asking_for_a_person_in_the_first_message_hands_off_at_once() -> None:
    understanding = ScriptedUnderstanding(reading("UNKNOWN", asks_for_human=True))
    tickets = Tickets()
    graph, trail = assemble(understanding, NeverCalled(), tickets)

    result = await graph.ainvoke({"state": make_state(user_request="转人工")})

    assert result["decision"].terminal.status is RunStatus.ESCALATED
    assert trail == ["understand", "escalate_or_safe_stop", "finalize"]
    call = tickets.calls[0]
    assert call["reason_code"] == "CUSTOMER_REQUESTED_HUMAN"
    assert call["order_id"] is None
    assert "转人工" not in call["evidence_summary"]


@pytest.mark.asyncio
async def test_asking_for_a_person_mid_conversation_ends_the_questions() -> None:
    """One question in, with a refund still unresolved: the customer asks for a person."""
    understanding = ScriptedUnderstanding(
        reading("REFUND_REQUEST"), reading("UNKNOWN", asks_for_human=True)
    )
    tickets = Tickets()
    graph, trail = assemble(understanding, Orders("order-101", "order-102"), tickets)

    results = await converse(graph, make_state(), "别问了，给我转人工")

    assert results[-1]["decision"].terminal.status is RunStatus.ESCALATED
    assert trail[-3:] == ["understand", "escalate_or_safe_stop", "finalize"]
    assert len(tickets.calls) == 1
    assert tickets.calls[0]["reason_code"] == "CUSTOMER_REQUESTED_HUMAN"
    # The question the customer was answering is kept for whoever picks the ticket up.
    asked = results[-1]["state"].questions_asked
    assert [(question.after_turn, question.kind) for question in asked] == [(0, "ORDER_AMBIGUOUS")]


@pytest.mark.asyncio
async def test_a_request_for_a_person_that_could_not_be_filed_says_so() -> None:
    failed = ToolEnvelope[TicketResult](
        success=False, errorCode="DEPENDENCY_UNAVAILABLE", retryable=True, latencyMs=1
    )
    understanding = ScriptedUnderstanding(reading("UNKNOWN", asks_for_human=True))
    graph, _ = assemble(understanding, NeverCalled(), Tickets(failed))

    result = await graph.ainvoke({"state": make_state(user_request="转人工")})

    terminal = result["decision"].terminal
    assert terminal.status is RunStatus.SAFE_STOP
    assert terminal.reason is SafeStopReason.CUSTOMER_REQUESTED_HUMAN
    message = _final_message(RunStatus.SAFE_STOP, result["state"], terminal.reason.value)
    assert message is not None
    assert "人工客服" in message


class FixedReply:
    """A model client that answers every call with the same JSON object."""

    def __init__(self, payload: dict[str, Any]) -> None:
        self._payload = payload

    async def complete_json(self, **_: Any) -> dict[str, Any]:
        return dict(self._payload)


@pytest.mark.asyncio
@pytest.mark.parametrize(("said", "expected"), [(True, True), (False, False), (None, False)])
async def test_the_adapter_passes_the_request_for_a_person_through(
    said: bool | None, expected: bool
) -> None:
    payload: dict[str, Any] = {"mentionsLogisticsProblem": False}
    if said is not None:
        payload["asksForHuman"] = said

    understood = await understand_request(
        "转人工",
        model=OpenAICompatibleRequestUnderstandingModel(FixedReply(payload)),  # type: ignore[arg-type]
    )

    assert understood.asks_for_human is expected
    assert understood.intent is RequestIntent.UNKNOWN
