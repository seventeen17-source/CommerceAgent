"""Minimal OpenAI-compatible JSON completion client for T030.

This layer owns only provider HTTP mechanics. It does not know AgentState, commerce identity,
business authorization, or Tool implementations. The API key is kept in an HTTP Authorization
header and is never returned from this module. It also does not know *which run* a call belongs to:
that attribution is the session's, which is why this module reports cost through a sink instead of
writing it anywhere itself.
"""

from __future__ import annotations

import json
import time
from collections.abc import Mapping
from typing import Any, Protocol

import httpx
from pydantic import SecretStr

from app.llm.usage import LlmUsageSink, parse_llm_usage

__all__ = [
    "JsonObjectModel",
    "LlmUsageSink",
    "ModelClientError",
    "ModelConfigurationError",
    "ModelResponseError",
    "OpenAICompatibleJsonClient",
]


class ModelClientError(RuntimeError):
    """Base error for model transport/protocol failures."""


class ModelConfigurationError(ModelClientError):
    """The model client cannot be created from the configured values."""


class ModelResponseError(ModelClientError):
    """The provider answered, but not with the JSON shape this adapter requires."""


class JsonObjectModel(Protocol):
    """Narrow provider-independent interface consumed by Agent understanding/routing code."""

    async def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        on_usage: LlmUsageSink | None = None,
    ) -> dict[str, object]:
        """Return one JSON object and no provider-specific response wrapper."""
        ...


class OpenAICompatibleJsonClient:
    """Small async client for the OpenAI-compatible chat-completions JSON surface."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: SecretStr,
        model_name: str,
        temperature: float = 0.0,
        timeout_seconds: float = 30.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        normalized_base_url = base_url.strip().rstrip("/")
        if not normalized_base_url:
            raise ModelConfigurationError("model base URL cannot be empty")
        if not model_name.strip():
            raise ModelConfigurationError("model name cannot be empty")
        if timeout_seconds <= 0:
            raise ModelConfigurationError("model timeout must be positive")

        self._model_name = model_name.strip()
        self._temperature = temperature
        self._client = httpx.AsyncClient(
            base_url=f"{normalized_base_url}/",
            timeout=timeout_seconds,
            transport=transport,
            headers={
                "Authorization": f"Bearer {api_key.get_secret_value()}",
                "Content-Type": "application/json",
            },
        )

    async def __aenter__(self) -> OpenAICompatibleJsonClient:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._client.aclose()

    async def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        on_usage: LlmUsageSink | None = None,
    ) -> dict[str, object]:
        """Request JSON mode and normalize the provider wrapper into one dict.

        Cost is reported **before** the answer is validated, because money is spent by the request
        and not by our ability to parse the reply. A malformed reply that went unmetered would make
        the month's cost look lowest exactly on the days something is broken.

        A failed attempt is reported too, as ``UNAVAILABLE``. A timeout may still have been billed
        on the provider's side and there is no response to read ``usage`` from; recording nothing
        would assert "this call was free", which is not something we can prove.
        """
        started = time.perf_counter()
        try:
            response = await self._client.post(
                "chat/completions",
                json={
                    "model": self._model_name,
                    "temperature": self._temperature,
                    "response_format": {"type": "json_object"},
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                },
            )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            self._report_usage(on_usage, payload={}, latency_ms=_elapsed_ms(started))
            raise ModelClientError("model request failed") from exc

        latency_ms = _elapsed_ms(started)
        # Bound before the try: a response whose body is not JSON still has to be reported, and an
        # unbound name here would turn a provider problem into a crash in the reporting path.
        payload: Any = {}
        try:
            payload = response.json()
            content = payload["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            self._report_usage(on_usage, payload=payload, latency_ms=latency_ms)
            raise ModelResponseError("model response is missing message content") from exc

        self._report_usage(on_usage, payload=payload, latency_ms=latency_ms)

        if not isinstance(content, str):
            raise ModelResponseError("model message content must be a JSON string")

        try:
            parsed = json.loads(content)
        except json.JSONDecodeError as exc:
            raise ModelResponseError("model message content is not valid JSON") from exc

        if not isinstance(parsed, dict):
            raise ModelResponseError("model JSON output must be an object")
        return parsed

    def _report_usage(
        self,
        sink: LlmUsageSink | None,
        *,
        payload: object,
        latency_ms: int,
    ) -> None:
        """Hand one measured call to the sink, or do nothing when metering is not configured.

        An exception from the sink is **not** swallowed: a store that cannot record cost will fail
        the next write anyway, and hiding this one would turn a broken metering path into a silent
        undercount.
        """
        if sink is None:
            return
        sink(
            parse_llm_usage(
                payload if isinstance(payload, Mapping) else {},
                model_name=self._model_name,
                latency_ms=latency_ms,
            )
        )


def _elapsed_ms(started: float) -> int:
    """Whole milliseconds, never negative.

    Rounded down on purpose: a sub-millisecond call is ``0`` here and that is a true statement,
    whereas rounding up would make every fast call look like it cost a millisecond.
    """
    return max(0, int((time.perf_counter() - started) * 1000))
