"""T030 tests for the OpenAI-compatible model adapter."""

from __future__ import annotations

import hashlib
import json
import time

import httpx
import pytest
from pydantic import SecretStr

from app.agent.openai_request_understanding import OpenAICompatibleRequestUnderstandingModel
from app.agent.request_understanding import RequestIntent, understand_request
from app.llm.openai_compatible import (
    MAX_RAW_CONTENT_CHARS,
    ModelClientError,
    ModelResponseError,
    OpenAICompatibleJsonClient,
)
from app.llm.usage import LlmUsage, LlmUsageSource


@pytest.mark.asyncio
async def test_real_adapter_sends_json_mode_without_business_context() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "intent": "REFUND_REQUEST",
                                    "mentionsLogisticsProblem": True,
                                    "mentionedOrderId": "order-001",
                                }
                            )
                        }
                    }
                ]
            },
        )

    async with OpenAICompatibleJsonClient(
        base_url="https://model.test/v1",
        api_key=SecretStr("unit-test-secret"),
        model_name="test-model",
        transport=httpx.MockTransport(handler),
    ) as client:
        result = await understand_request(
            "物流一直没到，帮我退 order-001",
            model=OpenAICompatibleRequestUnderstandingModel(client),
        )

    assert result.intent is RequestIntent.REFUND_REQUEST
    assert result.mentioned_order_id == "order-001"

    request = seen[0]
    assert request.url.path == "/v1/chat/completions"
    assert request.headers["authorization"] == "Bearer unit-test-secret"

    body = json.loads(request.content)
    assert body["response_format"] == {"type": "json_object"}
    assert body["messages"][1] == {
        "role": "user",
        "content": "物流一直没到，帮我退 order-001",
    }
    serialized = request.content.decode()
    assert "customer-001" not in serialized
    assert "Authorization" not in serialized
    assert "eligible" not in serialized


@pytest.mark.asyncio
async def test_provider_json_still_passes_through_understood_request_guard() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "intent": "REFUND_REQUEST",
                                    "mentionsLogisticsProblem": True,
                                    "mentionedOrderId": "order-001",
                                    "eligible": True,
                                }
                            )
                        }
                    }
                ]
            },
        )

    async with OpenAICompatibleJsonClient(
        base_url="https://model.test/v1",
        api_key=SecretStr("unit-test-secret"),
        model_name="test-model",
        transport=httpx.MockTransport(handler),
    ) as client:
        with pytest.raises(ValueError, match="no authority over"):
            await understand_request(
                "给我退款",
                model=OpenAICompatibleRequestUnderstandingModel(client),
            )


@pytest.mark.asyncio
async def test_invalid_provider_message_is_rejected_before_agent_state() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "not-json"}}]},
        )

    async with OpenAICompatibleJsonClient(
        base_url="https://model.test/v1",
        api_key=SecretStr("unit-test-secret"),
        model_name="test-model",
        transport=httpx.MockTransport(handler),
    ) as client:
        with pytest.raises(ModelResponseError):
            await understand_request(
                "给我退款",
                model=OpenAICompatibleRequestUnderstandingModel(client),
            )


@pytest.mark.asyncio
async def test_provider_usage_reaches_the_sink_with_a_measured_latency() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "id": "resp-abc",
                "system_fingerprint": "fp-123",
                "choices": [{"message": {"content": json.dumps({"intent": "UNKNOWN"})}}],
                "usage": {"prompt_tokens": 41, "completion_tokens": 7},
            },
        )

    reported: list[LlmUsage] = []
    async with OpenAICompatibleJsonClient(
        base_url="https://model.test/v1",
        api_key=SecretStr("unit-test-secret"),
        model_name="test-model",
        transport=httpx.MockTransport(handler),
    ) as client:
        await client.complete_json(
            system_prompt="s",
            user_prompt="u",
            on_usage=reported.append,
        )

    assert len(reported) == 1
    usage = reported[0]
    assert usage.source is LlmUsageSource.PROVIDER
    assert (usage.prompt_tokens, usage.completion_tokens) == (41, 7)
    assert usage.model_name == "test-model"
    assert usage.latency_ms >= 0
    # The only fields that can tell two calls apart when the model name is an alias.
    assert usage.provider_response_id == "resp-abc"
    assert usage.system_fingerprint == "fp-123"


@pytest.mark.asyncio
async def test_a_response_without_usage_is_metered_as_unavailable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": json.dumps({"intent": "UNKNOWN"})}}]},
        )

    reported: list[LlmUsage] = []
    async with OpenAICompatibleJsonClient(
        base_url="https://model.test/v1",
        api_key=SecretStr("unit-test-secret"),
        model_name="test-model",
        transport=httpx.MockTransport(handler),
    ) as client:
        await client.complete_json(system_prompt="s", user_prompt="u", on_usage=reported.append)

    assert reported[0].source is LlmUsageSource.UNAVAILABLE
    assert reported[0].prompt_tokens is None


@pytest.mark.asyncio
async def test_a_malformed_answer_is_still_metered() -> None:
    """Money is spent by the request, so an unparseable reply cannot be the free case."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "not-json"}}],
                "usage": {"prompt_tokens": 12, "completion_tokens": 3},
            },
        )

    reported: list[LlmUsage] = []
    async with OpenAICompatibleJsonClient(
        base_url="https://model.test/v1",
        api_key=SecretStr("unit-test-secret"),
        model_name="test-model",
        transport=httpx.MockTransport(handler),
    ) as client:
        with pytest.raises(ModelResponseError):
            await client.complete_json(
                system_prompt="s",
                user_prompt="u",
                on_usage=reported.append,
            )

    assert len(reported) == 1
    assert reported[0].source is LlmUsageSource.PROVIDER
    assert reported[0].completion_tokens == 3
    assert reported[0].raw_content == "not-json"
    assert reported[0].parse_error == "NOT_JSON"


@pytest.mark.asyncio
async def test_a_long_answer_is_kept_as_a_marked_prefix() -> None:
    """Truncation has to announce itself, or a prefix gets quoted as the whole answer later."""
    long_text = "x" * (MAX_RAW_CONTENT_CHARS + 50)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": long_text}}],
                "usage": {"prompt_tokens": 5, "completion_tokens": 5},
            },
        )

    reported: list[LlmUsage] = []
    async with OpenAICompatibleJsonClient(
        base_url="https://model.test/v1",
        api_key=SecretStr("unit-test-secret"),
        model_name="test-model",
        transport=httpx.MockTransport(handler),
    ) as client:
        with pytest.raises(ModelResponseError):
            await client.complete_json(
                system_prompt="s",
                user_prompt="u",
                on_usage=reported.append,
            )

    usage = reported[0]
    assert usage.content_truncated is True
    assert usage.content_chars == MAX_RAW_CONTENT_CHARS + 50
    assert usage.raw_content is not None
    assert len(usage.raw_content) == MAX_RAW_CONTENT_CHARS


@pytest.mark.parametrize(
    ("setting", "expected"),
    [(None, "absent"), (False, False), (True, True)],
)
@pytest.mark.asyncio
async def test_the_thinking_switch_is_sent_only_when_it_is_set(
    setting: bool | None, expected: object
) -> None:
    """Unset must send nothing: a provider that does not know the field may refuse the request."""
    sent: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": json.dumps({"intent": "UNKNOWN"})}}]},
        )

    async with OpenAICompatibleJsonClient(
        base_url="https://model.test/v1",
        api_key=SecretStr("unit-test-secret"),
        model_name="test-model",
        enable_thinking=setting,
        transport=httpx.MockTransport(handler),
    ) as client:
        await client.complete_json(system_prompt="s", user_prompt="u")

    assert sent[0].get("enable_thinking", "absent") == expected


@pytest.mark.asyncio
async def test_the_request_is_measured_so_encoding_damage_is_visible() -> None:
    """A mangled body keeps its character count but loses bytes: that gap is the detector."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "id": "resp-abc",
                "choices": [{"message": {"content": json.dumps({"intent": "UNKNOWN"})}}],
                "usage": {"prompt_tokens": 5, "completion_tokens": 5},
            },
        )

    reported: list[LlmUsage] = []
    async with OpenAICompatibleJsonClient(
        base_url="https://model.test/v1",
        api_key=SecretStr("unit-test-secret"),
        model_name="test-model",
        transport=httpx.MockTransport(handler),
    ) as client:
        await client.complete_json(
            system_prompt="s",
            user_prompt="我要退款",
            on_usage=reported.append,
        )

    usage = reported[0]
    assert usage.request_sha256 is not None
    assert len(usage.request_sha256) == 64
    assert usage.request_chars is not None
    assert usage.request_utf8_bytes is not None
    # Four CJK characters cost three bytes each, so the byte count must exceed the char count.
    # Sending through a codepage that replaces them with '?' would make the two numbers equal.
    assert usage.request_utf8_bytes - usage.request_chars >= 8


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [200, 400])
async def test_every_report_says_which_prompt_was_sent_and_how_long_the_input_was(
    status: int,
) -> None:
    """A failed call is stamped too: "which prompt was it" matters most when the call went wrong."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status,
            json={
                "choices": [{"message": {"content": json.dumps({"intent": "UNKNOWN"})}}],
                "usage": {"prompt_tokens": 5, "completion_tokens": 5},
            },
        )

    reported: list[LlmUsage] = []
    async with OpenAICompatibleJsonClient(
        base_url="https://model.test/v1",
        api_key=SecretStr("unit-test-secret"),
        model_name="test-model",
        max_attempts=1,
        transport=httpx.MockTransport(handler),
    ) as client:
        try:
            await client.complete_json(
                system_prompt="你是售后助手",
                user_prompt="我要退款",
                on_usage=reported.append,
            )
        except ModelClientError:
            assert status == 400

    assert len(reported) == 1
    assert reported[0].system_prompt_sha256 == hashlib.sha256("你是售后助手".encode()).hexdigest()
    assert reported[0].user_prompt_chars == 4
    # A count and a hash only: the customer's words are not carried in the measurement.
    assert "我要退款" not in repr(reported[0])


@pytest.mark.asyncio
async def test_a_rate_limit_is_retried_and_the_row_says_so() -> None:
    """A retry that is not counted makes availability look better than it is."""
    responses = [429, 200]

    def handler(request: httpx.Request) -> httpx.Response:
        status = responses.pop(0)
        if status == 429:
            return httpx.Response(429, json={"error": "rate limited"})
        return httpx.Response(
            200,
            json={
                "id": "resp-1",
                "choices": [{"message": {"content": json.dumps({"intent": "UNKNOWN"})}}],
                "usage": {"prompt_tokens": 5, "completion_tokens": 5},
            },
        )

    reported: list[LlmUsage] = []
    async with OpenAICompatibleJsonClient(
        base_url="https://model.test/v1",
        api_key=SecretStr("unit-test-secret"),
        model_name="test-model",
        max_attempts=3,
        retry_base_seconds=0.0,
        transport=httpx.MockTransport(handler),
    ) as client:
        result = await client.complete_json(
            system_prompt="s",
            user_prompt="u",
            on_usage=reported.append,
        )

    assert result == {"intent": "UNKNOWN"}
    assert reported[0].attempts == 2
    assert reported[0].http_status is None


@pytest.mark.asyncio
async def test_a_persistent_500_stops_after_the_budget() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(500, json={"error": "boom"})

    reported: list[LlmUsage] = []
    async with OpenAICompatibleJsonClient(
        base_url="https://model.test/v1",
        api_key=SecretStr("unit-test-secret"),
        model_name="test-model",
        max_attempts=2,
        retry_base_seconds=0.0,
        transport=httpx.MockTransport(handler),
    ) as client:
        with pytest.raises(ModelClientError):
            await client.complete_json(
                system_prompt="s",
                user_prompt="u",
                on_usage=reported.append,
            )

    assert calls == 2
    assert reported[0].attempts == 2
    assert reported[0].http_status == 500


@pytest.mark.asyncio
async def test_a_400_is_not_retried() -> None:
    """A bad request stays bad; retrying it only doubles the bill."""
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(400, json={"error": "bad request"})

    reported: list[LlmUsage] = []
    async with OpenAICompatibleJsonClient(
        base_url="https://model.test/v1",
        api_key=SecretStr("unit-test-secret"),
        model_name="test-model",
        max_attempts=3,
        retry_base_seconds=0.0,
        transport=httpx.MockTransport(handler),
    ) as client:
        with pytest.raises(ModelClientError):
            await client.complete_json(
                system_prompt="s",
                user_prompt="u",
                on_usage=reported.append,
            )

    assert calls == 1
    assert reported[0].attempts == 1
    assert reported[0].http_status == 400


@pytest.mark.asyncio
async def test_the_total_deadline_stops_the_retry_loop() -> None:
    """Three attempts of a long timeout is a 90-second wait; the deadline is the ceiling."""
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        # Burn more wall clock than the whole budget: the next loop iteration must refuse to try.
        time.sleep(0.02)
        raise httpx.ReadTimeout("slow")

    reported: list[LlmUsage] = []
    async with OpenAICompatibleJsonClient(
        base_url="https://model.test/v1",
        api_key=SecretStr("unit-test-secret"),
        model_name="test-model",
        timeout_seconds=1.0,
        max_attempts=5,
        retry_base_seconds=0.0,
        total_deadline_seconds=0.01,
        transport=httpx.MockTransport(handler),
    ) as client:
        with pytest.raises(ModelClientError):
            await client.complete_json(
                system_prompt="s",
                user_prompt="u",
                on_usage=reported.append,
            )

    assert reported[0].transport_error == "DEADLINE_BUDGET_EXCEEDED"
    assert calls == 1


@pytest.mark.asyncio
async def test_a_transport_failure_is_reported_without_content() -> None:
    """A timeout may have been billed; the row must exist and must not invent an answer."""

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("timed out")

    reported: list[LlmUsage] = []
    async with OpenAICompatibleJsonClient(
        base_url="https://model.test/v1",
        api_key=SecretStr("unit-test-secret"),
        model_name="test-model",
        transport=httpx.MockTransport(handler),
    ) as client:
        with pytest.raises(ModelClientError):
            await client.complete_json(
                system_prompt="s",
                user_prompt="u",
                on_usage=reported.append,
            )

    assert len(reported) == 1
    assert reported[0].source is LlmUsageSource.UNAVAILABLE
    assert reported[0].raw_content is None
    assert reported[0].transport_error == "TIMEOUT_CONNECT"


@pytest.mark.asyncio
async def test_a_429_is_recorded_with_its_status_code() -> None:
    """A status code is an aggregate-able fact; the string 'request failed' is not."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": "rate limited"})

    reported: list[LlmUsage] = []
    async with OpenAICompatibleJsonClient(
        base_url="https://model.test/v1",
        api_key=SecretStr("unit-test-secret"),
        model_name="test-model",
        transport=httpx.MockTransport(handler),
    ) as client:
        with pytest.raises(ModelClientError):
            await client.complete_json(
                system_prompt="s",
                user_prompt="u",
                on_usage=reported.append,
            )

    assert reported[0].transport_error == "HTTP_429"
    assert reported[0].http_status == 429
    assert reported[0].parse_error is None


@pytest.mark.asyncio
async def test_a_connection_failure_names_the_network_rather_than_the_provider() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("name resolution failed")

    reported: list[LlmUsage] = []
    async with OpenAICompatibleJsonClient(
        base_url="https://model.test/v1",
        api_key=SecretStr("unit-test-secret"),
        model_name="test-model",
        transport=httpx.MockTransport(handler),
    ) as client:
        with pytest.raises(ModelClientError):
            await client.complete_json(
                system_prompt="s",
                user_prompt="u",
                on_usage=reported.append,
            )

    assert reported[0].transport_error == "CONNECT_ERROR"
    assert reported[0].http_status is None
