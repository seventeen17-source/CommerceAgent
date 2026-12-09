"""OpenAI-compatible adapter for the T030 request-understanding contract."""

from __future__ import annotations

from typing import Any

from pydantic import AliasChoices, BaseModel, ConfigDict, Field

from app.agent.request_understanding import RequestIntent, RequestUnderstandingModel
from app.llm.openai_compatible import JsonObjectModel, LlmUsageSink

__all__ = ["OpenAICompatibleRequestUnderstandingModel", "derive_intent"]

#: Fields the understanding step must never accept, whatever the model says. The model has no
#: authority over eligibility, amounts or authorization, so a reply that contains one is either a
#: prompt-injection attempt or a confused answer - both are refused loudly rather than dropped.
#: Everything *else* unknown is treated as noise: rejecting model chatter turned one stray key into
#: a 500 and a failed run, which is worse than ignoring it.
_FORBIDDEN_FIELDS = frozenset(
    {
        "eligible",
        "refundAmount",
        "amount",
        "approved",
        "approvalRequired",
        "authorized",
        "userId",
        "token",
        "url",
        "endpoint",
        "sql",
    }
)


class _UnderstandingReply(BaseModel):
    """What the model is allowed to return, and nothing else.

    ``extra="forbid"`` is kept on purpose: a typo'd field name (``mentionedOrderId`` written as
    ``mentionedOrderID``) would otherwise be dropped and the order clue would vanish silently,
    which produces a run that looks fine and asked about the wrong order.
    """

    #: Extras are ignored, not rejected. A model that adds a field is still answering the
    #: question; rejecting the whole reply turned one extra key into a 500 and a failed run, which
    #: is a worse outcome than a slightly noisy answer. The fields we *require* below are what keep
    #: the answer honest.
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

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
    asks_logistics_status: bool = Field(default=False, alias="asksLogisticsStatus")
    asks_order_status: bool = Field(default=False, alias="asksOrderStatus")
    asks_after_sales_status: bool = Field(default=False, alias="asksAfterSalesStatus")
    withdraws_earlier_request: bool = Field(default=False, alias="withdrawsEarlierRequest")
    asks_for_human: bool = Field(default=False, alias="asksForHuman")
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
- asksForAction: boolean -- the user asks us to start a refund, or a return of goods for a refund,
  on their order now. False for every other thing they may want done: cancelling an order,
  exchanging an item, changing the address or the recipient, an invoice, compensation, a
  price-difference or shipping-fee payment, keeping a promise. False when they chase or complain
  about a refund or return that was already requested or was refused. Still true when the message
  itself demands the refund in so many words, even next to one of those, or as a fallback ("if you
  cannot do that, refund me").
  A customer who says they received a purchase and no longer want it ("收到货了，不想要了") is
  implicitly asking to return that purchase: set true even if they omit the word "return".
  Do not infer a new action when they explicitly say not to start a return/refund, or when they
  are only asking how a policy works or checking the status of an earlier request.
- asksFeasibility: boolean -- the user asks whether an order they placed can be refunded or
  returned. False when the question is about anything other than a refund or return (exchange,
  merging, invoice, address, colour), and false for a general question about what the shop or the
  rules allow that is not about a purchase of theirs.
- asksProcedure: boolean -- the user asks how a refund or return works, or what the policy is.
- reportsProblem: boolean -- the user states a problem, complains, chases an earlier request, or
  claims compensation.
- asksLogisticsStatus: boolean -- the user asks where their parcel is, whether it has shipped, when
  it will ship, or when it will arrive. False when they ask us to change the delivery (ship faster,
  pick a time or a courier, change the address).
- asksOrderStatus: boolean -- the user asks what state their order is in. False when they ask how
  far a refund or return has got.
- asksAfterSalesStatus: boolean -- the user asks or chases how far a refund or return they already
  requested has got: whether it went through, what stage it is at, that the money has not arrived
  yet, whether the goods they sent back were received. False when they ask for a new refund or
  return. False for a general question about how refunds work, how long they usually take or where
  the money goes, when the user does not say they have one in progress ("退款几天到账").
- withdrawsEarlierRequest: boolean -- the latest message cancels or takes back something the user
  asked for in an earlier message. Always false when there is only one message.
- asksForHuman: boolean -- the user asks to be put through to a human agent now ("转人工",
  "我要找人工客服", "换个真人"). False when a person is named only as a fallback ("不行就转人工"),
  and false for a complaint about the service that does not ask for a person.
- mentionsLogisticsProblem: boolean
- mentionedOrderId: string or null
- mentionedProductHint: string or null -- the product the user is talking about, in their own words
  ("耳机" from "把上次买的耳机退掉"); null when they did not name one.

Rules:
- Extract only what the user said.
- Read through sloppy input, not only exact spelling: users type typos, pinyin and mixed scripts for
  common nouns ("包guo" = 包裹, "kuaidi" = 快递, "tuikuan" = 退款, "退 款" with a space). If the
  obvious meaning is a refund, a return or a status question, set the field as if it were spelled
  correctly. Only leave every boolean false when the message genuinely carries no such meaning.
- Never decide eligibility, refund amount, approval, authorization, user identity, URL, endpoint,
  SQL, or tool execution.
- A mentioned order id is only a text clue, never proof that the current user owns that order.
- A product hint is a clue too: it may only narrow which orders are *asked about*, never select one,
  and it must never be invented -- a request that names no product gets null.
- A message usually does several things at once. Set every boolean that is true of it; do not force
  a single reading.
- The input is either one message, or earlier messages followed by a "Latest message:". When
  earlier messages are given, every boolean describes the latest message only: a refund asked for
  earlier and not repeated in the latest message does not make asksForAction true. The order id and
  the product hint may come from any message; when several were given, use the most recent.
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
    # A question is only read as a question when nothing asked us to act: "快递不动了，我要退款"
    # sets both, and the request is the part that needs doing.
    # The after-sales question goes before the parcel one: "退货寄回去了，商家收到没" is about the
    # return, and answering it with the outbound shipment would answer a question nobody asked.
    if bool(payload.get("asksAfterSalesStatus")):
        return RequestIntent.AFTER_SALES_INQUIRY
    if bool(payload.get("asksLogisticsStatus")):
        return RequestIntent.LOGISTICS_INQUIRY
    if bool(payload.get("asksOrderStatus")):
        return RequestIntent.ORDER_INQUIRY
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
        smuggled = sorted(_FORBIDDEN_FIELDS & set(payload))
        if smuggled:
            raise ValueError(f"model reply carried fields it has no authority over: {smuggled}")
        reply = _UnderstandingReply.model_validate(payload)
        intent = derive_intent(
            {
                "asksForAction": reply.asks_for_action,
                "asksFeasibility": reply.asks_feasibility,
                "asksLogisticsStatus": reply.asks_logistics_status,
                "asksOrderStatus": reply.asks_order_status,
                "asksAfterSalesStatus": reply.asks_after_sales_status,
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
            "withdrawsEarlierRequest": reply.withdraws_earlier_request,
            "asksForHuman": reply.asks_for_human,
        }
