"""Minimal OpenAI-compatible JSON completion client for T030.

This layer owns only provider HTTP mechanics. It does not know AgentState, commerce identity,
business authorization, or Tool implementations. The API key is kept in an HTTP Authorization
header and is never returned from this module. It also does not know *which run* a call belongs to:
that attribution is the session's, which is why this module reports cost through a sink instead of
writing it anywhere itself.

It reports **one** measurement per attempt, on every path - success, unreadable answer, and
transport failure. A call that raised is still a call that may have been billed, and an answer we
could not parse is exactly the case someone will need to explain later.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import random
import re
import time
from collections.abc import Mapping
from dataclasses import replace
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any, Protocol

import httpx
from pydantic import SecretStr

from app.llm.usage import LlmUsage, LlmUsageSink, parse_llm_usage

__all__ = [
    "JsonObjectModel",
    "LlmUsageSink",
    "ModelClientError",
    "ModelConfigurationError",
    "ModelResponseError",
    "OpenAICompatibleJsonClient",
    "classify_transport_error",
]

#: Timeout flavours. Kept apart because they mean different things: a connect timeout is a network
#: or DNS problem, a read timeout is the provider being slow, a pool timeout is ourselves.
_TIMEOUT_KINDS: dict[type[httpx.TimeoutException], str] = {
    httpx.ConnectTimeout: "TIMEOUT_CONNECT",
    httpx.ReadTimeout: "TIMEOUT_READ",
    httpx.WriteTimeout: "TIMEOUT_WRITE",
    httpx.PoolTimeout: "TIMEOUT_POOL",
}

#: How much of the model's answer is kept as evidence.
#:
#: Truncation rather than rejection: what a reader needs is usually one field ("it said UNKNOWN"),
#: which lives in the prefix. ``content_truncated`` marks the row so nobody later quotes a prefix as
#: if it were the whole answer, and ``content_chars`` preserves the original size.
MAX_RAW_CONTENT_CHARS = 2000

#: Statuses worth another attempt. 429 is "slow down", 5xx is "the far side broke".
_RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})

#: Failures with no response that are worth another attempt. A connect error can be a blip; a
#: timeout on read means the provider was slow, not that the request was wrong.
_RETRYABLE_TRANSPORT = frozenset(
    {
        "TIMEOUT",
        "TIMEOUT_CONNECT",
        "TIMEOUT_READ",
        "TIMEOUT_WRITE",
        "TIMEOUT_POOL",
        "TIMEOUT_ATTEMPT",
        "CONNECT_ERROR",
        "TRANSPORT_ERROR",
    }
)


def _is_retryable(transport_error: str, http_status: int | None) -> bool:
    """Whether the same request could plausibly succeed unchanged.

    Not retryable: 4xx (a malformed request or a bad key stays bad however many times we ask) and
    anything we cannot name. The cost of a wrong retry is a doubled bill, so the default is no.
    """
    if http_status is not None:
        return http_status in _RETRYABLE_STATUS
    return transport_error in _RETRYABLE_TRANSPORT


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
        timeout_seconds: float = 10.0,
        max_attempts: int = 2,
        retry_base_seconds: float = 0.5,
        total_deadline_seconds: float = 20.0,
        enable_thinking: bool | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        normalized_base_url = base_url.strip().rstrip("/")
        if not normalized_base_url:
            raise ModelConfigurationError("model base URL cannot be empty")
        if not model_name.strip():
            raise ModelConfigurationError("model name cannot be empty")
        if timeout_seconds <= 0:
            raise ModelConfigurationError("model timeout must be positive")
        if max_attempts < 1:
            raise ModelConfigurationError("max_attempts must be at least 1")
        if retry_base_seconds < 0:
            raise ModelConfigurationError("retry_base_seconds must not be negative")
        if total_deadline_seconds <= 0:
            raise ModelConfigurationError("total_deadline_seconds must be positive")

        self._model_name = model_name.strip()
        self._temperature = temperature
        self._timeout_seconds = timeout_seconds
        self._max_attempts = max_attempts
        self._retry_base_seconds = retry_base_seconds
        #: Wall-clock ceiling for the whole call, retries included.
        #:
        #: Without it, three attempts of a 30-second timeout is a 90-second user wait - worse than
        #: failing fast. The deadline is what turns "retries" from an unbounded amplifier into a
        #: bounded policy.
        self._total_deadline_seconds = total_deadline_seconds
        #: ``None`` sends nothing. ``enable_thinking`` is a provider extension, not part of the
        #: OpenAI surface, and a provider that does not know it may reject the whole request.
        self._enable_thinking = enable_thinking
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
        # The body is built explicitly so the exact bytes can be hashed and measured. Posting with
        # ``json=`` would have httpx serialise a second time, and then the hash would describe a
        # different byte string than the one that left the process.
        body: dict[str, object] = {
            "model": self._model_name,
            "temperature": self._temperature,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        if self._enable_thinking is not None:
            body["enable_thinking"] = self._enable_thinking
        request_body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        on_usage = _with_prompt_shape(
            on_usage, system_prompt=system_prompt, user_prompt=user_prompt
        )

        started = time.perf_counter()
        attempts = 0
        while True:
            attempts += 1
            remaining = self._total_deadline_seconds - (time.perf_counter() - started)
            if remaining <= 0:
                self._report(
                    on_usage,
                    payload={},
                    latency_ms=_elapsed_ms(started),
                    request_body=request_body,
                    transport_error="DEADLINE_BUDGET_EXCEEDED",
                    attempts=attempts - 1,
                )
                raise ModelClientError("model request failed (DEADLINE_BUDGET_EXCEEDED)")
            try:
                # httpx's own timeout bounds the gap between reads, not the whole exchange: a
                # server that dribbles bytes can stay under it for a minute. And asyncio.wait_for
                # is not a hard bound either - if the inner coroutine swallows the cancellation,
                # the call runs to completion anyway. Waiting on a task we can *abandon* is the only
                # version that bounds wall time.
                inner = asyncio.create_task(
                    self._client.post(
                        "chat/completions",
                        content=request_body,
                        headers={"Content-Type": "application/json"},
                    )
                )
                done, _pending = await asyncio.wait(
                    {inner}, timeout=min(self._timeout_seconds, remaining)
                )
                if not done:
                    inner.cancel()
                    # Swallow whatever the abandoned task eventually does; the caller has already
                    # been told the attempt timed out.
                    inner.add_done_callback(lambda task: task.cancelled() or task.exception())
                    raise TimeoutError("attempt exceeded the budget")
                response = inner.result()
                response.raise_for_status()
                break
            except (httpx.HTTPError, TimeoutError) as exc:
                if isinstance(exc, TimeoutError):
                    # The wait bounded min(per-attempt, remaining). Which one it was decides whether
                    # another attempt is allowed at all: a per-attempt timeout inside the budget is
                    # retryable, an exhausted budget is not.
                    if remaining <= self._timeout_seconds:
                        transport_error, http_status = "DEADLINE_BUDGET_EXCEEDED", None
                    else:
                        transport_error, http_status = "TIMEOUT_ATTEMPT", None
                else:
                    transport_error, http_status = classify_transport_error(exc)
                retryable = _is_retryable(transport_error, http_status)
                if not retryable or attempts >= self._max_attempts:
                    self._report(
                        on_usage,
                        payload={},
                        latency_ms=_elapsed_ms(started),
                        request_body=request_body,
                        transport_error=transport_error,
                        http_status=http_status,
                        attempts=attempts,
                    )
                    raise ModelClientError(f"model request failed ({transport_error})") from exc
                # Jitter, not a fixed delay: several workers backing off for the same duration
                # collide again at the end of it.
                # Exponential backoff with jitter: a fixed delay makes several workers that failed
                # together retry together. S311 is about crypto randomness; this is load spreading.
                delay = (
                    self._retry_base_seconds * (2 ** (attempts - 1)) * random.uniform(0.5, 1.5)  # noqa: S311
                )
                # Only a response can carry a Retry-After; a timeout has no headers to read.
                honoured = _retry_after_seconds(exc) if isinstance(exc, httpx.HTTPError) else None
                if honoured is not None:
                    # The provider's instruction wins when it is longer than our backoff. A shorter
                    # one changes nothing: our own jitter already waits at least that long.
                    delay = max(delay, honoured)
                # Sleeping past the deadline would spend the budget without another attempt, so the
                # wait is clamped to what is left.
                left = self._total_deadline_seconds - (time.perf_counter() - started)
                await asyncio.sleep(max(0.0, min(delay, left)))

        latency_ms = _elapsed_ms(started)
        # Bound before the try: a response whose body is not JSON still has to be reported, and an
        # unbound name here would turn a provider problem into a crash in the reporting path.
        payload: Any = {}
        try:
            payload = response.json()
            content = payload["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            self._report(
                on_usage,
                payload=payload,
                latency_ms=latency_ms,
                request_body=request_body,
                attempts=attempts,
                parse_error="MISSING_CONTENT",
            )
            raise ModelResponseError("model response is missing message content") from exc

        if not isinstance(content, str):
            self._report(
                on_usage,
                payload=payload,
                latency_ms=latency_ms,
                request_body=request_body,
                attempts=attempts,
                parse_error="MISSING_CONTENT",
            )
            raise ModelResponseError("model message content must be a JSON string")

        # Reported after the parse attempt but before any schema validation: the row has to say
        # whether *we* could read the answer, and a schema rejection happens one layer up, where the
        # text in ``raw_content`` is the explanation. A successful repair is recorded as the
        # ``parse_error`` value rather than hidden: "this batch needed 40 fence strips" is a fact
        # about the provider, and a clean row would erase it.
        try:
            parsed, repair = _decode_json_content(content)
        except _JsonUnreadable as exc:
            self._report(
                on_usage,
                payload=payload,
                latency_ms=latency_ms,
                request_body=request_body,
                attempts=attempts,
                content=content,
                parse_error=exc.kind,
            )
            raise ModelResponseError(f"model message content is unusable ({exc.kind})") from exc

        self._report(
            on_usage,
            payload=payload,
            latency_ms=latency_ms,
            request_body=request_body,
            attempts=attempts,
            content=content,
            parse_error=repair,
        )
        return parsed

    def _report(
        self,
        sink: LlmUsageSink | None,
        *,
        payload: object,
        latency_ms: int,
        request_body: bytes | None = None,
        content: str | None = None,
        parse_error: str | None = None,
        transport_error: str | None = None,
        http_status: int | None = None,
        attempts: int = 1,
    ) -> None:
        """Hand one measured call to the sink, or do nothing when metering is not configured.

        An exception from the sink is **not** swallowed: a store that cannot record cost will fail
        the next write anyway, and hiding this one would turn a broken metering path into a silent
        undercount.
        """
        if sink is None:
            return
        usage = parse_llm_usage(
            payload if isinstance(payload, Mapping) else {},
            model_name=self._model_name,
            latency_ms=latency_ms,
        )
        if request_body is not None:
            usage = replace(
                usage,
                request_sha256=hashlib.sha256(request_body).hexdigest(),
                request_chars=len(request_body.decode("utf-8", errors="replace")),
                request_utf8_bytes=len(request_body),
            )
        if isinstance(payload, Mapping):
            # Provider-reported identity, kept only when it really is a string: an invented id would
            # be worse than a missing one, because it could be reconciled against and be wrong.
            response_id = payload.get("id")
            fingerprint = payload.get("system_fingerprint")
            usage = replace(
                usage,
                provider_response_id=response_id if isinstance(response_id, str) else None,
                system_fingerprint=fingerprint if isinstance(fingerprint, str) else None,
            )
        if content is not None:
            usage = replace(
                usage,
                raw_content=content[:MAX_RAW_CONTENT_CHARS],
                content_chars=len(content),
                content_truncated=len(content) > MAX_RAW_CONTENT_CHARS,
            )
        sink(
            replace(
                usage,
                parse_error=parse_error,
                transport_error=transport_error,
                http_status=http_status,
                attempts=attempts,
            )
        )


def _with_prompt_shape(
    sink: LlmUsageSink | None, *, system_prompt: str, user_prompt: str
) -> LlmUsageSink | None:
    """Stamp every report of one call with which prompt it used and how long its input was.

    Wrapped once per call rather than passed to each report: a call can be reported from seven
    places, and a report that forgot the stamp would read as "no prompt was sent".
    """
    if sink is None:
        return None
    prompt_sha256 = hashlib.sha256(system_prompt.encode("utf-8")).hexdigest()
    user_chars = len(user_prompt)

    def stamped(usage: LlmUsage) -> None:
        sink(replace(usage, system_prompt_sha256=prompt_sha256, user_prompt_chars=user_chars))

    return stamped


class _JsonUnreadable(Exception):
    """The provider's message content is not a JSON object we are willing to guess at."""

    def __init__(self, kind: str, detail: str) -> None:
        super().__init__(detail)
        self.kind = kind


#: A fenced block is the one wrapper a model reliably emits around an otherwise valid object.
#: Anchored to the whole content on purpose: a fence in the middle of prose means the answer has
#: extra text, and guessing which part was meant is how a truncated object gets accepted.
_FENCE = re.compile(r"\A\s*```[A-Za-z0-9_-]*\s*\n(?P<body>.*?)\n?\s*```\s*\Z", re.DOTALL)


def _decode_json_content(content: str) -> tuple[dict[str, object], str | None]:
    """Parse the model's JSON, repairing only two shapes and naming every repair.

    Repairs are narrow on purpose:

    * a fenced code block wrapping the whole answer (``\\`\\`\\`json ... \\`\\`\\``);
    * literal control characters inside a string, which ``strict=False`` accepts.

    A repair that leaves no trace is indistinguishable from a clean parse in the eval table, so
    each one is returned as a label and recorded as ``parse_error``. Trailing commas, single
    quotes, truncated objects and prose-wrapped fragments are **not** repaired: those are exactly
    the cases where a guess produces a plausible object with wrong fields - worse than a failure
    that gets counted and retried.

    Raises :class:`_JsonUnreadable` with ``NOT_JSON`` or ``NOT_OBJECT`` so the caller can report
    *why* without inventing a code.
    """
    candidates: list[tuple[str, str | None]] = [(content, None)]
    fenced = _FENCE.match(content)
    if fenced:
        candidates.append((fenced.group("body"), "REPAIRED_FENCE"))

    last: json.JSONDecodeError | None = None
    for text, label in candidates:
        for strict, suffix in ((True, None), (False, "REPAIRED_CONTROL_CHARS")):
            try:
                parsed = json.loads(text, strict=strict)
            except json.JSONDecodeError as exc:
                last = exc
                continue
            if not isinstance(parsed, dict):
                raise _JsonUnreadable("NOT_OBJECT", "top-level JSON value is not an object")
            repair = "+".join(part for part in (label, suffix) if part) or None
            return parsed, repair
    raise _JsonUnreadable("NOT_JSON", str(last) if last is not None else "empty content")


def _retry_after_seconds(exc: httpx.HTTPError) -> float | None:
    """The provider's own backoff instruction, when it sent one.

    ``Retry-After`` is either a delta in seconds or an HTTP date. Honouring it matters because a
    fixed 0.5s backoff against a 429 that said "wait 7" spends every attempt inside the window the
    provider asked us to stay out of, and can get the key throttled harder.

    ``None`` means "no instruction" - not "zero", which would be a different claim.
    """
    if not isinstance(exc, httpx.HTTPStatusError):
        return None
    raw = exc.response.headers.get("retry-after")
    if raw is None:
        return None
    raw = raw.strip()
    if not raw:
        return None
    try:
        return max(0.0, float(raw))
    except ValueError:
        pass
    try:
        when = parsedate_to_datetime(raw)
    except (TypeError, ValueError):
        return None
    if when is None:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    return max(0.0, (when - datetime.now(UTC)).total_seconds())


def classify_transport_error(exc: httpx.HTTPError) -> tuple[str, int | None]:
    """Name the failure instead of collapsing it into "request failed".

    A status error is the only case where a response exists, so it is the only case with a code
    worth storing. Everything else never got an answer, and the distinction between "the network
    never connected" and "the provider stopped answering" is the difference between fixing our side
    and retrying.
    """
    if isinstance(exc, httpx.HTTPStatusError):
        return f"HTTP_{exc.response.status_code}", exc.response.status_code
    for kind, label in _TIMEOUT_KINDS.items():
        if isinstance(exc, kind):
            return label, None
    if isinstance(exc, httpx.TimeoutException):
        return "TIMEOUT", None
    if isinstance(exc, httpx.ConnectError):
        return "CONNECT_ERROR", None
    return "TRANSPORT_ERROR", None


def _elapsed_ms(started: float) -> int:
    """Whole milliseconds, never negative.

    Rounded down on purpose: a sub-millisecond call is ``0`` here and that is a true statement,
    whereas rounding up would make every fast call look like it cost a millisecond.
    """
    return max(0, int((time.perf_counter() - started) * 1000))
