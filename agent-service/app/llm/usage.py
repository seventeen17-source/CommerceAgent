"""What one model call cost, measured where the answer actually exists.

Token counts are the provider's numbers, not ours: only its tokenizer knows how a Chinese prompt or
a tool-shaped JSON body splits. A count derived from ``len(prompt)`` would be plausible and wrong,
and a plausible wrong cost is worse than a missing one - it gets quoted in a report and nobody
re-checks it.

This module is deliberately pure: it reads a payload and returns a frozen fact. Writing that fact
somewhere belongs to the caller that knows which run paid for it.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

__all__ = [
    "LlmCallRecorder",
    "LlmCallSite",
    "LlmUsage",
    "LlmUsageSink",
    "LlmUsageSource",
    "current_llm_call_site",
    "llm_call_site",
    "parse_llm_usage",
]


@dataclass(frozen=True)
class LlmCallSite:
    """Where in a run a model call is made, and how much conversation it was shown.

    These are the caller's facts, not the client's: the HTTP client cannot know which step it is
    serving, and the recorder is bound when the graph is built, before any step exists.
    """

    #: The run step the call belongs to - the same counter Tool calls are traced under.
    step_index: int
    #: Customer turns shown to the model, and the oldest ones left out. ``None`` when the call's
    #: input is not a conversation.
    turns_shown: int | None = None
    turns_omitted: int | None = None


_CALL_SITE: ContextVar[LlmCallSite | None] = ContextVar("llm_call_site", default=None)


@contextmanager
def llm_call_site(site: LlmCallSite) -> Iterator[None]:
    """Declare the call site for model calls made inside the block.

    A context variable rather than a parameter because the path from a node to the recorder runs
    through the model protocols, and widening every one of them (and every test double) to carry a
    step would put run bookkeeping into interfaces that only describe what is asked of a model. It
    is reset on exit, so a call made outside any block records no step instead of the last one.
    """
    token = _CALL_SITE.set(site)
    try:
        yield
    finally:
        _CALL_SITE.reset(token)


def current_llm_call_site() -> LlmCallSite | None:
    """The call site declared around the running code, or ``None`` when there is none."""
    return _CALL_SITE.get()


#: How one already-measured call reaches a sink that does not need to know its purpose.
type LlmUsageSink = Callable[[LlmUsage], None]

#: How a run-scoped recorder accepts a call: the measurement plus what the call was for.
#:
#: ``purpose`` is a positional string rather than an enum so the adapter layer stays unaware of the
#: run model; the database constraint is what pins the allowed values.
type LlmCallRecorder = Callable[[LlmUsage, str], None]


class LlmUsageSource(StrEnum):
    """Where the numbers came from.

    ``UNAVAILABLE`` is a recorded fact, not a placeholder: the call happened and cost something, we
    simply were not told what. A reader can act on that (enable a provider flag, change providers);
    a zero cannot be acted on, because it is indistinguishable from a free call.
    """

    PROVIDER = "PROVIDER"
    UNAVAILABLE = "UNAVAILABLE"


@dataclass(frozen=True)
class LlmUsage:
    """What one model call cost, and what it answered.

    Cost and evidence travel together because they are two facts about the *same* event: a failed
    call and an expensive call are the same row, and splitting them means one of the two is always
    missing when someone is trying to explain what happened.

    ``raw_content`` is the model's message content, truncated. ``parse_error`` is our own failure to
    read it (missing content, not JSON, not an object) - a schema-level rejection happens later, and
    is explained by reading ``raw_content`` rather than by a rewritten error code.
    """

    model_name: str
    latency_ms: int
    source: LlmUsageSource
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    raw_content: str | None = None
    content_chars: int | None = None
    content_truncated: bool = False
    parse_error: str | None = None
    #: Provider-assigned identity of this request (the response ``id``), when it returns one.
    provider_response_id: str | None = None
    #: Provider-reported model build fingerprint.
    #:
    #: This is the only field that can answer "did the alias start serving a different model
    #: between these two failures" - the model name cannot, because the version is not addressable.
    system_fingerprint: str | None = None
    #: What we actually sent. Paired with ``raw_content`` so a bad answer can be attributed to the
    #: model or to our own request, instead of guessed.
    request_sha256: str | None = None
    request_chars: int | None = None
    request_utf8_bytes: int | None = None
    #: Which system prompt was sent, and how long the user-side prompt was. A hash and a count, so
    #: "the prompt changed" and "the input grew" are answerable without keeping customer text.
    system_prompt_sha256: str | None = None
    user_prompt_chars: int | None = None
    #: Why no usable response arrived (``TIMEOUT_READ`` / ``CONNECT_ERROR`` / ...). Mutually
    #: exclusive with ``parse_error``: one says "we never got a body", the other says "the body was
    #: not JSON".
    transport_error: str | None = None
    #: Status code of a non-2xx response. Kept as an integer so it can be grouped and compared; a
    #: code embedded in a string would need a regex to answer "how many 429s this hour".
    http_status: int | None = None
    #: How many transport attempts this call cost. ``> 1`` means a retry happened, which is the
    #: difference between "the provider was healthy" and "the provider failed once and we hid it".
    attempts: int = 1


def parse_llm_usage(
    payload: Mapping[str, Any],
    *,
    model_name: str,
    latency_ms: int,
) -> LlmUsage:
    """Read ``usage`` out of a provider payload, or report that it was not usable.

    Absent and malformed are deliberately the same answer. A provider that returns
    ``{"usage": {"prompt_tokens": "79"}}`` has told us nothing aggregatable, and coercing the string
    here would produce an aggregate that no reader could tell apart from a real one.
    """
    usage = payload.get("usage")
    prompt_tokens = _token_count(usage, "prompt_tokens")
    completion_tokens = _token_count(usage, "completion_tokens")
    if prompt_tokens is None or completion_tokens is None:
        return LlmUsage(
            model_name=model_name,
            latency_ms=latency_ms,
            source=LlmUsageSource.UNAVAILABLE,
        )
    return LlmUsage(
        model_name=model_name,
        latency_ms=latency_ms,
        source=LlmUsageSource.PROVIDER,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
    )


def _token_count(usage: Any, key: str) -> int | None:
    """One non-negative integer, or ``None`` when the provider did not give one.

    ``bool`` is excluded on purpose: ``True`` is an ``int`` in Python, and a provider that answered
    ``"prompt_tokens": true`` should be recorded as "no number", not as one token.
    """
    if not isinstance(usage, Mapping):
        return None
    value = usage.get(key)
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if value >= 0 else None
