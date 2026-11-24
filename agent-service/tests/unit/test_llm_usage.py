"""Tests for reading a provider's cost report.

The point of these tests is the difference between "zero" and "unknown": a cost table that turns a
missing ``usage`` into ``0`` looks healthiest exactly when the provider stopped reporting.
"""

from __future__ import annotations

from app.llm.usage import LlmUsageSource, parse_llm_usage


def test_provider_numbers_are_taken_as_given() -> None:
    usage = parse_llm_usage(
        {"usage": {"prompt_tokens": 41, "completion_tokens": 7}},
        model_name="test-model",
        latency_ms=123,
    )

    assert usage.source is LlmUsageSource.PROVIDER
    assert usage.prompt_tokens == 41
    assert usage.completion_tokens == 7
    assert usage.latency_ms == 123
    assert usage.model_name == "test-model"


def test_a_payload_without_usage_is_unavailable_rather_than_free() -> None:
    usage = parse_llm_usage({}, model_name="test-model", latency_ms=5)

    assert usage.source is LlmUsageSource.UNAVAILABLE
    assert usage.prompt_tokens is None
    assert usage.completion_tokens is None


def test_usage_is_all_or_nothing() -> None:
    """Half a report is not usable: one token column cannot be aggregated without the other."""
    usage = parse_llm_usage(
        {"usage": {"prompt_tokens": 41}},
        model_name="test-model",
        latency_ms=5,
    )

    assert usage.source is LlmUsageSource.UNAVAILABLE
    assert usage.prompt_tokens is None


def test_string_numbers_are_not_coerced() -> None:
    """A provider that quotes its numbers has told us nothing aggregatable."""
    usage = parse_llm_usage(
        {"usage": {"prompt_tokens": "41", "completion_tokens": "7"}},
        model_name="test-model",
        latency_ms=5,
    )

    assert usage.source is LlmUsageSource.UNAVAILABLE


def test_booleans_are_not_counts() -> None:
    """``True`` is an ``int`` in Python; recording it as one token would be a fabrication."""
    usage = parse_llm_usage(
        {"usage": {"prompt_tokens": True, "completion_tokens": True}},
        model_name="test-model",
        latency_ms=5,
    )

    assert usage.source is LlmUsageSource.UNAVAILABLE


def test_negative_counts_are_rejected() -> None:
    usage = parse_llm_usage(
        {"usage": {"prompt_tokens": -1, "completion_tokens": 7}},
        model_name="test-model",
        latency_ms=5,
    )

    assert usage.source is LlmUsageSource.UNAVAILABLE
