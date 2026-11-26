"""OpenAI-compatible adapter for the T030 request-understanding contract."""

from __future__ import annotations

from typing import Any

from pydantic import AliasChoices, BaseModel, ConfigDict, Field

from app.agent.request_understanding import RequestIntent, RequestUnderstandingModel
from app.llm.openai_compatible import JsonObjectModel, LlmUsageSink

__all__ = ["OpenAICompatibleRequestUnderstandingModel", "derive_intent"]


class _UnderstandingReply(BaseModel):
    """What the model is allowed to return, and nothing else.

    ``extra="forbid"`` is kept on purpose: a typo'd field name (``mentionedOrderId`` written as
    ``mentionedOrderID``) would otherwise be dropped and the order clue would vanish silently,
    which produces a run that looks fine and asked about the wrong order.
    """

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    asks_for_action: bool = Field(default=False, alias="asksForAction")
    #: The model sometimes writes `asksForFeasibility` (English habit, one word longer). Both
    #: spellings are accepted rather than one being silently dropped; a dropped fact is a wrong
    #: decision with no trace.
    asks_feasibility: bool = Field(
        default=False,
        validation_alias=AliasChoices("asksFeasibility", "asksForFeasibility"),
    )
    asks_procedure: bool = Field(default=False, alias="asksProcedure")
    reports_problem: bool = Field(default=False, alias="reportsProblem")
    mentions_logistics_problem: bool = Field(alias="mentionsLogisticsProblem")
    mentioned_order_id: str | None = Field(default=None, alias="mentionedOrderId")
    mentioned_product_hint: str | None = Field(default=None, alias="mentionedProductHint")
    #: Only present when a recorded or older prompt answers the schema directly.
    intent: str | None = None

#: The prompt asks for **facts** and nothing else. The decision lives in :func:`derive_intent`,
#: which is why this text carries no worked examples: an example is only needed to communicate a
#: judgement the reader cannot otherwise pin down, and the model no longer makes that judgement.
_SYSTEM_PROMPT = """You classify one commerce after-sales request.

Return exactly one JSON object with these fields:
- asksForAction: boolean -- the user asks us to perform a refund or return on their order now.
- asksFeasibility: boolean -- the user asks whether their own order can be refunded or returned.
- asksProcedure: boolean -- the user asks how a refund or return works, or what the policy is.
- reportsProblem: boolean -- the user states a problem, complains, chases an earlier request, or
  claims compensation.
- mentionsLogisticsProblem: boolean
- mentionedOrderId: string or null
- mentionedProductHint: string or null -- the product the user is talking about, in their own words
  ("耳机" from "把上次买的耳机退掉"); null when they did not name one.

Rules:
- Extract only what the user said.
- Never decide eligibility, refund amount, approval, authorization, user identity, URL, endpoint,
  SQL, or tool execution.
- A mentioned order id is only a text clue, never proof that the current user owns that order.
- A product hint is a clue too: it may only narrow which orders are *asked about*, never select one,
  and it must never be invented -- a request that names no product gets null.
- A message usually does several things at once. Set every boolean that is true of it; do not force
  a single reading.
"""


def derive_intent(payload: dict[str, Any]) -> RequestIntent:
    """Turn the model's facts into our intent, in code rather than in prose.

    This is the part that has to be testable, so it is a function with no model in it. A message
    that asks us to act, or asks whether its own order can be acted on, is a request. Everything
    else - procedure questions, complaints, chases, compensation claims - is not, however often
    the topic words appear.

    When the payload also carries an explicit ``intent`` (older prompts, recorded fixtures), it is
    honoured: a model that answers the old schema should not be silently re-read under the new one.
    """
    explicit = payload.get("intent")
    if explicit is not None:
        return RequestIntent(str(explicit))
    if bool(payload.get("asksForAction")) or bool(payload.get("asksFeasibility")):
        return RequestIntent.REFUND_REQUEST
    return RequestIntent.UNKNOWN


class OpenAICompatibleRequestUnderstandingModel(RequestUnderstandingModel):
    """Adapt a generic JSON model client to the narrow T030 understanding interface."""

    def __init__(self, client: JsonObjectModel, *, on_usage: LlmUsageSink | None = None) -> None:
        self._client = client
        self._on_usage = on_usage

    async def understand_request(self, user_request: str) -> object:
        payload = await self._client.complete_json(
            system_prompt=_SYSTEM_PROMPT,
            user_prompt=user_request,
            on_usage=self._on_usage,
        )
        # The raw reply is measured and recorded before this runs, so a derivation failure cannot
        # lose the evidence of what the model actually said.
        reply = _UnderstandingReply.model_validate(payload)
        intent = derive_intent(
            {
                "asksForAction": reply.asks_for_action,
                "asksFeasibility": reply.asks_feasibility,
                "intent": reply.intent,
            }
        )
        # The fact fields are *not* forwarded: UnderstoodRequest forbids extras, and the facts are
        # this module's business, not the contract's. Only the derived intent crosses the boundary.
        return {
            "intent": intent.value,
            "mentionsLogisticsProblem": reply.mentions_logistics_problem,
            "mentionedOrderId": reply.mentioned_order_id,
            "mentionedProductHint": reply.mentioned_product_hint,
        }
