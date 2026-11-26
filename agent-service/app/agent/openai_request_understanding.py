"""OpenAI-compatible adapter for the T030 request-understanding contract."""

from __future__ import annotations

from app.agent.request_understanding import RequestUnderstandingModel
from app.llm.openai_compatible import JsonObjectModel, LlmUsageSink

__all__ = ["OpenAICompatibleRequestUnderstandingModel"]

_SYSTEM_PROMPT = """You classify one commerce after-sales request.

Return exactly one JSON object with these fields:
- intent: REFUND_REQUEST or UNKNOWN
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
- If the request is not a refund request, use UNKNOWN.
- Classify by what the user wants to happen now, not by which words appear. Ask "is this user asking
  us to act on their order?", not "is this user talking about refunds?".
- Asking us to act is REFUND_REQUEST, whether it is phrased as a plain request, as a permission
  question ("这个退了行吗"), or as a short exclamation.
- Reporting a problem, complaining, chasing an earlier request, claiming compensation, or asking
  about procedure and policy is UNKNOWN, however often the topic words appear.
- A message that states a problem and then asks whether it can be returned or refunded is asking us
  to act: "坏了，能退不" is REFUND_REQUEST. A complaint states a problem and demands accountability;
  a feasibility question ties that problem to an action.
"""


class OpenAICompatibleRequestUnderstandingModel(RequestUnderstandingModel):
    """Adapt a generic JSON model client to the narrow T030 understanding interface."""

    def __init__(self, client: JsonObjectModel, *, on_usage: LlmUsageSink | None = None) -> None:
        self._client = client
        self._on_usage = on_usage

    async def understand_request(self, user_request: str) -> object:
        return await self._client.complete_json(
            system_prompt=_SYSTEM_PROMPT,
            user_prompt=user_request,
            on_usage=self._on_usage,
        )
