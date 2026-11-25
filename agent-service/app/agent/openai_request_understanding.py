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
- Asking how a process works is not a request for the action. A question about procedure or policy
  ("怎么申请退货？流程是什么") is UNKNOWN; an explicit request to act ("帮我退掉这个订单") is
  REFUND_REQUEST.
  - "怎么申请退货？流程是什么" -> intent UNKNOWN
  - "我要退货，帮我退掉 order-001" -> intent REFUND_REQUEST
- A request phrased as a permission question is still a request when the user's intent is clear:
  "退一个可以吗" means "I want to return one". Only questions about *how* the process works are
  UNKNOWN.
  - "收到两个一模一样的，退一个可以吗" -> intent REFUND_REQUEST
- A complaint, a chase for an existing refund, a claim for compensation, or a question about how an
  earlier request was handled is NOT a request: use UNKNOWN, even when 退款 / 退货 appears repeatedly.
  - "退货退款不到账，联系客服一直未解决" -> intent UNKNOWN
- A short exclamation asking for the action itself is a request, not a question.
  - "我只退款不退货" -> intent REFUND_REQUEST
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
