"""The two repairs this client performs, and the failures it refuses to guess at.

The point is not "the parser works". It is that a repair is *labelled*: a batch whose rows say
``REPAIRED_FENCE`` is a different operational fact from a clean batch, and only a test that reads
the recorded ``parse_error`` keeps that distinction from disappearing into "we had a good day".

The other half is the refusals. Trailing commas, truncated objects and prose-wrapped fragments are
not repaired, because a guess that yields a plausible object with wrong fields is worse than a
failure that gets counted.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from app.llm.openai_compatible import (
    ModelClientError,
    ModelResponseError,
    OpenAICompatibleJsonClient,
    _decode_json_content,
    _JsonUnreadable,
    _retry_after_seconds,
)
from app.llm.usage import LlmUsage


def _ok(content: str) -> dict[str, Any]:
    return {
        "id": "resp-1",
        "choices": [{"message": {"content": content}}],
        "usage": {"prompt_tokens": 3, "completion_tokens": 2},
    }


def _client(handler: Any, **kwargs: Any) -> OpenAICompatibleJsonClient:
    return OpenAICompatibleJsonClient(
        base_url="https://model.test/v1",
        api_key=SecretStr("test-key"),
        model_name="test-model",
        transport=httpx.MockTransport(handler),
        **kwargs,
    )


def _status_error(status: int, headers: dict[str, str] | None = None) -> httpx.HTTPStatusError:
    request = httpx.Request("POST", "https://model.test/v1/chat/completions")
    response = httpx.Response(status, headers=headers or {}, request=request)
    with pytest.raises(httpx.HTTPStatusError) as caught:
        response.raise_for_status()
    return caught.value


def test_clean_json_needs_no_repair() -> None:
    parsed, repair = _decode_json_content('{"intent": "REFUND_REQUEST"}')
    assert parsed == {"intent": "REFUND_REQUEST"}
    assert repair is None


def test_fenced_block_is_repaired_and_labelled() -> None:
    parsed, repair = _decode_json_content('```json\n{"intent": "UNKNOWN"}\n```')
    assert parsed == {"intent": "UNKNOWN"}
    assert repair == "REPAIRED_FENCE"


def test_literal_control_character_is_repaired_and_labelled() -> None:
    parsed, repair = _decode_json_content('{"note": "line one\nline two"}')
    assert parsed == {"note": "line one\nline two"}
    assert repair == "REPAIRED_CONTROL_CHARS"


def test_trailing_comma_is_not_repaired() -> None:
    with pytest.raises(_JsonUnreadable) as caught:
        _decode_json_content('{"intent": "UNKNOWN",}')
    assert caught.value.kind == "NOT_JSON"


def test_truncated_object_is_not_repaired() -> None:
    with pytest.raises(_JsonUnreadable) as caught:
        _decode_json_content('{"intent": "UNK')
    assert caught.value.kind == "NOT_JSON"


def test_prose_wrapped_fragment_is_not_repaired() -> None:
    with pytest.raises(_JsonUnreadable):
        _decode_json_content('好的，结果是 {"intent": "UNKNOWN"} 以上。')


def test_non_object_is_rejected_rather_than_unwrapped() -> None:
    with pytest.raises(_JsonUnreadable) as caught:
        _decode_json_content('[{"intent": "UNKNOWN"}]')
    assert caught.value.kind == "NOT_OBJECT"


@pytest.mark.asyncio
async def test_client_records_the_repair_in_the_usage_row() -> None:
    usage: list[LlmUsage] = []

    fenced = '```json\n{"a": 1}\n```'
    async with _client(lambda request: httpx.Response(200, json=_ok(fenced))) as client:
        result = await client.complete_json(
            system_prompt="classify", user_prompt="x", on_usage=usage.append
        )

    assert result == {"a": 1}
    assert usage[0].parse_error == "REPAIRED_FENCE"
    assert usage[0].transport_error is None


@pytest.mark.asyncio
async def test_client_fails_closed_on_unreadable_content() -> None:
    usage: list[LlmUsage] = []

    async with _client(lambda request: httpx.Response(200, json=_ok('{"a": 1,'))) as client:
        with pytest.raises(ModelResponseError):
            await client.complete_json(
                system_prompt="classify", user_prompt="x", on_usage=usage.append
            )

    assert usage[0].parse_error == "NOT_JSON"
    assert usage[0].raw_content == '{"a": 1,'


def test_retry_after_accepts_seconds_and_http_dates() -> None:
    assert _retry_after_seconds(_status_error(429, {"retry-after": "7"})) == 7.0
    past = "Wed, 21 Oct 2015 07:28:00 GMT"
    assert _retry_after_seconds(_status_error(429, {"retry-after": past})) == 0.0


def test_retry_after_absent_or_garbage_is_not_an_instruction() -> None:
    assert _retry_after_seconds(_status_error(429)) is None
    assert _retry_after_seconds(_status_error(429, {"retry-after": "soon"})) is None
    # A transport error has no response, so it cannot carry an instruction either.
    assert _retry_after_seconds(httpx.ConnectError("no route")) is None


@pytest.mark.asyncio
async def test_client_waits_out_retry_after_instead_of_retrying_immediately() -> None:
    """The proof is the call count: honouring the header means the second attempt never fits."""

    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(429, headers={"retry-after": "5"}, json={"error": "slow down"})
        return httpx.Response(200, json=_ok("{}"))

    async with _client(
        handler,
        total_deadline_seconds=0.5,
        max_attempts=3,
        retry_base_seconds=0.01,
    ) as client:
        with pytest.raises(ModelClientError) as caught:
            await client.complete_json(system_prompt="classify", user_prompt="x")

    assert "DEADLINE_BUDGET_EXCEEDED" in str(caught.value)
    assert len(calls) == 1
