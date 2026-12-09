"""Unit tests for the production assembly and the two rules ``/input`` adds.

No database and no network: the graph is assembled with a stub Tool layer, the Tool *registry* is
real (it is what checks that every registered capability is bound), and the request rules are
checked against the state model that owns the constraint.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.agent.routing import Node, SafeStopReason, safe_stop_reason_for
from app.agent.state import (
    AgentState,
    WriteIntent,
    WriteOutcome,
    advance,
    append_user_turn,
    grant_turn_budget,
)
from app.agent.wiring import build_agent_graph
from app.api.runs import _USER_REQUEST_MAX, GraphRunDriver, _merge_user_input
from app.config.settings import Settings
from app.tools import CommerceTools


async def unused_persist(
    state: AgentState, intent: WriteIntent, outcome: WriteOutcome
) -> AgentState:
    raise AssertionError("assembling the graph must not persist anything")


def unused_trace(facts: Any, risk: Any) -> None:
    raise AssertionError("assembling the graph must not record anything")


def unused_usage(usage: Any, purpose: str) -> None:
    raise AssertionError("assembling the graph must not meter anything")


def make_state(**overrides: Any) -> AgentState:
    base: dict[str, Any] = {
        "run_id": uuid4(),
        "principal": {"user_id": "customer-001", "role": "CUSTOMER"},
        "user_request": "我的包裹卡在路上了，我要退款",
        "intent": None,
    }
    base.update(overrides)
    return AgentState.model_validate(base)


def test_the_production_graph_contains_every_node() -> None:
    """An incomplete node map raises in ``build_graph``, so this pins the assembled result."""

    graph = build_agent_graph(
        tools=CommerceTools(client=MagicMock(), auth=MagicMock()),
        model_client=MagicMock(),
        persist_intent=unused_persist,
        record_trace=unused_trace,
        record_llm_call=unused_usage,
    )

    assembled = {str(name) for name in graph.get_graph().nodes}
    assert {str(node) for node in Node} <= assembled


def test_the_request_cap_matches_the_state_model() -> None:
    """The constant is a copy, so this is the assertion that keeps it from drifting."""
    assert _USER_REQUEST_MAX == 4000
    make_state(user_request="x" * _USER_REQUEST_MAX)
    with pytest.raises(Exception, match="user_request"):
        make_state(user_request="x" * (_USER_REQUEST_MAX + 1))


def test_a_follow_up_is_appended_and_never_truncated() -> None:
    state = make_state(user_request="我要退款")

    merged = _merge_user_input(state, "补充：订单号 order-001")

    assert merged.startswith("我要退款")
    assert merged.endswith("补充：订单号 order-001")


def test_the_first_message_is_turn_zero() -> None:
    state = make_state(user_request="我要退款")

    assert [(turn.index, turn.text) for turn in state.turns] == [(0, "我要退款")]


def test_a_follow_up_becomes_its_own_turn_and_the_request_follows() -> None:
    state = append_user_turn(make_state(user_request="我要退款"), "订单 order-001")

    assert [(turn.index, turn.text) for turn in state.turns] == [
        (0, "我要退款"),
        (1, "订单 order-001"),
    ]
    assert state.user_request == _merge_user_input(
        make_state(user_request="我要退款"), "订单 order-001"
    )


def test_a_checkpoint_written_before_turns_existed_still_loads() -> None:
    old = make_state(user_request="我要退款").model_dump(mode="json")
    del old["turns"]

    restored = AgentState.model_validate(old)

    assert [turn.text for turn in restored.turns] == ["我要退款"]


def test_the_request_cannot_change_without_a_turn_recording_it() -> None:
    state = make_state(user_request="我要退款")

    with pytest.raises(ValueError, match="turns joined in order"):
        advance(state, user_request="我要退款，订单 order-002")


def test_turns_out_of_order_are_refused() -> None:
    state = append_user_turn(make_state(user_request="我要退款"), "订单 order-001")
    payload = state.model_dump(mode="json")
    payload["turns"].reverse()

    with pytest.raises(ValueError, match="numbered"):
        AgentState.model_validate(payload)


def test_a_follow_up_that_does_not_fit_is_refused_rather_than_cut() -> None:
    state = make_state(user_request="x" * (_USER_REQUEST_MAX - 5))

    with pytest.raises(HTTPException) as refused:
        _merge_user_input(state, "y" * 100)

    assert refused.value.status_code == 422
    assert refused.value.detail == "USER_REQUEST_TOO_LONG"


def test_a_new_turn_is_allowed_a_fresh_set_of_steps() -> None:
    spent = advance(make_state(max_steps=12), step_count=12)

    granted = grant_turn_budget(spent, per_turn=12, run_total=60)

    assert granted.max_steps == 24
    # The count is the position of each tool call in the trace, so it carries on.
    assert granted.step_count == 12


def test_a_turn_that_spent_little_does_not_bank_the_rest() -> None:
    """Twelve steps per turn, not twelve per turn plus whatever earlier turns left over."""
    barely_used = advance(make_state(max_steps=12), step_count=2)

    granted = grant_turn_budget(barely_used, per_turn=12, run_total=60)

    assert granted.max_steps == 14


def test_the_run_total_caps_what_turns_can_add_up_to() -> None:
    near_the_ceiling = advance(make_state(max_steps=55), step_count=55)

    granted = grant_turn_budget(near_the_ceiling, per_turn=12, run_total=60)

    assert granted.max_steps == 60


def test_at_the_run_total_nothing_is_added_and_the_run_stays_out_of_steps() -> None:
    exhausted = advance(make_state(max_steps=60), step_count=60)

    granted = grant_turn_budget(exhausted, per_turn=12, run_total=60)

    assert granted.max_steps == 60
    assert safe_stop_reason_for(granted) is SafeStopReason.BUDGET_EXHAUSTED


def test_a_run_total_below_what_the_run_already_has_takes_nothing_away() -> None:
    state = advance(make_state(max_steps=12), step_count=3)

    granted = grant_turn_budget(state, per_turn=12, run_total=5)

    assert granted.max_steps == 12


def test_six_short_turns_no_longer_spend_the_whole_run() -> None:
    """The conversation that used to stop with BUDGET_EXHAUSTED on its sixth message."""
    state = make_state(user_request="帮我退了", max_steps=12)
    for text in ["等一下", "我回来了", "再等等", "好了", "耳机那个"]:
        # Each turn so far: understand, then resolve the order.
        state = advance(state, step_count=state.step_count + 2)
        state = grant_turn_budget(append_user_turn(state, text), per_turn=12, run_total=60)

    assert state.step_count == 10
    assert state.max_steps - state.step_count == 12
    assert safe_stop_reason_for(state) is None


@pytest.mark.parametrize(("per_turn", "run_total"), [(0, 60), (12, 0)])
def test_an_allowance_of_nothing_is_refused(per_turn: int, run_total: int) -> None:
    with pytest.raises(ValueError, match="at least 1"):
        grant_turn_budget(make_state(), per_turn=per_turn, run_total=run_total)


_PLACEHOLDER_SECRET = "test-placeholder-not-a-real-secret"

_PLACEHOLDER_ISSUER = "test-issuer"


def test_the_real_driver_refuses_before_a_run_exists() -> None:
    """A run nobody can advance would be a RUNNING row that is not resumable by design."""
    driver = GraphRunDriver()

    with pytest.raises(HTTPException) as refused:
        driver.check(
            Settings(
                environment="test",
                commerce_jwt_issuer=_PLACEHOLDER_ISSUER,
                commerce_jwt_secret=_PLACEHOLDER_SECRET,
                # Named explicitly because Settings is a BaseSettings: without this the answer would
                # depend on whatever the environment happens to carry.
                model_api_key=None,
            )
        )

    assert refused.value.status_code == 503
    assert refused.value.detail == "MODEL_API_KEY_NOT_CONFIGURED"
