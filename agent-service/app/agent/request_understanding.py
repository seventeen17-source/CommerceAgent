"""Structured output contract for T030 request understanding.

This module defines what the language-understanding step may say about untrusted user text.
It deliberately does not contain business authorization fields such as refund amount,
eligibility, approval, endpoint, URL, or user identity.

A mentioned order id is only a clue extracted from text. It is not an authoritative
``AgentState.resolved_order_id`` until a typed Tool reaches Java and ownership is confirmed.
"""

from __future__ import annotations

from collections.abc import Sequence
from enum import StrEnum
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field

from app.agent.state import Identifier

__all__ = [
    "READ_ONLY_INTENTS",
    "RequestIntent",
    "RequestUnderstandingModel",
    "UnderstoodRequest",
    "effective_intent",
    "render_conversation",
    "understand_request",
]


class RequestIntent(StrEnum):
    """Intent values owned by the Python Agent orchestration layer."""

    REFUND_REQUEST = "REFUND_REQUEST"
    #: The customer only wants to know where the parcel is. Answered by one logistics read.
    LOGISTICS_INQUIRY = "LOGISTICS_INQUIRY"
    #: The customer only wants to know the state of an order. Answered by the order read itself.
    ORDER_INQUIRY = "ORDER_INQUIRY"
    #: The customer only wants to know how far a refund or return already requested has got.
    #: Answered by one read of the order's after-sales records.
    AFTER_SALES_INQUIRY = "AFTER_SALES_INQUIRY"
    UNKNOWN = "UNKNOWN"


#: Intents that ask a question and authorise nothing. A run holding one of these may read, and may
#: never reach eligibility, approval or a write -- routing checks this set, not the absence of a
#: refund intent, so an intent added later is not read-only by accident.
READ_ONLY_INTENTS: frozenset[str] = frozenset(
    {
        RequestIntent.LOGISTICS_INQUIRY.value,
        RequestIntent.ORDER_INQUIRY.value,
        RequestIntent.AFTER_SALES_INQUIRY.value,
    }
)


class UnderstoodRequest(BaseModel):
    """Narrow, non-authoritative interpretation of one user request.

    The model may identify the user's goal and extract two *clues* -- an order-id-shaped one and a
    product-shaped one. It may not decide whether the request is allowed, choose a refund amount,
    or select arbitrary backend capabilities; and a clue it extracts is never authority: an order
    id still has to be confirmed by an ownership-validated read, and a product hint only narrows.
    """

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    intent: RequestIntent
    mentions_logistics_problem: bool = Field(alias="mentionsLogisticsProblem")
    mentioned_order_id: Identifier | None = Field(default=None, alias="mentionedOrderId")
    #: A product-shaped clue ("耳机"), which is what makes a vague request filterable at all (T044).
    #: Optional and bounded: the model does the wording, the matcher does the selecting.
    mentioned_product_hint: str | None = Field(
        default=None, alias="mentionedProductHint", max_length=64
    )
    #: The latest message takes back something the customer asked for earlier ("算了不退了").
    withdraws_earlier_request: bool = Field(default=False, alias="withdrawsEarlierRequest")
    #: The latest message asks to be put through to a person now ("转人工"). A fact about what the
    #: customer said, like the others here; whether the run hands off on it is routing's decision.
    asks_for_human: bool = Field(default=False, alias="asksForHuman")


def render_conversation(turns: Sequence[str], *, omitted: int = 0) -> str:
    """The text the understanding model reads for a conversation of customer turns.

    One turn is passed through untouched, so a single-message run reads exactly what it always
    did. With more, the latest message is set apart: what the customer wants is judged from it,
    while the earlier ones stay visible as the place an order number may have been given.

    ``omitted`` is how many older turns were left out before ``turns``. The model is told, and the
    numbering continues from there: a lone remaining turn must not read as a first message, because
    a first message cannot take anything back.
    """
    if not turns:
        raise ValueError("a conversation has at least one turn")
    if omitted < 0:
        raise ValueError("omitted cannot be negative")
    if len(turns) == 1 and omitted == 0:
        return turns[0]
    lines = [f"({omitted} older messages are not shown.)"] if omitted else []
    lines += [f"{number}. {text}" for number, text in enumerate(turns[:-1], start=omitted + 1)]
    earlier = "\n".join(lines)
    return f"{_EARLIER_HEADING}\n{earlier}\n\n{_LATEST_HEADING}\n{turns[-1]}"


_EARLIER_HEADING = "Earlier messages from the same customer, oldest first:"
_LATEST_HEADING = "Latest message:"


def effective_intent(
    understood: UnderstoodRequest, *, previous: str | None, is_follow_up: bool
) -> RequestIntent:
    """What the run should now be doing, given the latest message and what it was doing before.

    Three rules, all in code so they can be tested without a model:

    * A follow-up that states no goal of its own ("订单 order-001") is an answer to our question,
      so the goal the run already had carries on.
    * A follow-up that takes the earlier request back ends that goal. Whatever the latest message
      asks for instead stands on its own.
    * A follow-up that both takes a request back and asks for a write is asked about rather than
      acted on. Guessing wrong in one direction costs a question; in the other it moves money the
      customer just said they did not want moved.
    """
    latest = understood.intent
    if not is_follow_up:
        return latest
    if understood.withdraws_earlier_request:
        return latest if latest.value in READ_ONLY_INTENTS else RequestIntent.UNKNOWN
    if latest is RequestIntent.UNKNOWN and previous is not None:
        try:
            return RequestIntent(previous)
        except ValueError:
            return RequestIntent.UNKNOWN
    return latest


class RequestUnderstandingModel(Protocol):
    """Minimal model boundary used by the request-understanding step.

    The adapter receives only the user's natural-language request. Authentication, principal,
    Java business facts, and tool implementations stay outside the model boundary.
    """

    async def understand_request(self, user_request: str) -> object:
        """Return JSON-like structured output for one user request."""
        ...


async def understand_request(
    user_request: str,
    *,
    model: RequestUnderstandingModel,
) -> UnderstoodRequest:
    """Interpret untrusted language and validate the model structured output.

    This function intentionally does not mutate AgentState. T030 later decides how a validated
    language clue becomes a candidate order, while T032 owns graph-node state transitions.
    """

    raw_output = await model.understand_request(user_request)
    return UnderstoodRequest.model_validate(raw_output)
