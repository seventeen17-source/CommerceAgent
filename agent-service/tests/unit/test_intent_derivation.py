"""The intent decision is a function, so it is tested as one.

These cases exist because the boundary used to live in prompt prose, where "does a permission
question count as a request" could only be checked by spending model calls and reading labels.
It is now a pure function: same inputs, same output, no network.
"""

from __future__ import annotations

import pytest

from app.agent.openai_request_understanding import derive_intent
from app.agent.request_understanding import RequestIntent


@pytest.mark.parametrize(
    ("facts", "expected"),
    [
        # A plain request.
        ({"asksForAction": True}, RequestIntent.REFUND_REQUEST),
        # "这个能退吗" - feasibility about their own order.
        ({"asksFeasibility": True}, RequestIntent.REFUND_REQUEST),
        # "包裹三天没动，这个能退吗" - a problem plus a feasibility question.
        ({"asksFeasibility": True, "reportsProblem": True}, RequestIntent.REFUND_REQUEST),
        # A complaint or chase: reports a problem, asks us to act on nothing.
        ({"reportsProblem": True}, RequestIntent.UNKNOWN),
        # "怎么申请退货" - procedure only.
        ({"asksProcedure": True}, RequestIntent.UNKNOWN),
        # A procedure question that also mentions the problem it is about.
        ({"asksProcedure": True, "reportsProblem": True}, RequestIntent.UNKNOWN),
        # Nothing recognised.
        ({}, RequestIntent.UNKNOWN),
    ],
)
def test_intent_is_derived_from_facts(facts: dict[str, bool], expected: RequestIntent) -> None:
    assert derive_intent(facts) is expected


def test_an_explicit_intent_wins_over_facts() -> None:
    """A recorded fixture or an older prompt may answer the schema directly.

    Silently re-reading such a payload under the new rules would turn a stored example into a
    different example, which is exactly how an offline replay stops reproducing.
    """
    assert derive_intent({"intent": "REFUND_REQUEST"}) is RequestIntent.REFUND_REQUEST
    assert derive_intent({"intent": "UNKNOWN", "asksForAction": True}) is RequestIntent.UNKNOWN
