"""The one rule that decides whether a percentile may be published."""

from __future__ import annotations

from app.trace.metrics import MIN_SAMPLE_FOR_PERCENTILE, is_publishable_sample


def test_the_threshold_itself_is_publishable() -> None:
    """The boundary belongs to the inclusive side; off-by-one here silently silences a report."""
    assert is_publishable_sample(MIN_SAMPLE_FOR_PERCENTILE) is True


def test_one_observation_short_is_not_publishable() -> None:
    assert is_publishable_sample(MIN_SAMPLE_FOR_PERCENTILE - 1) is False


def test_an_empty_table_is_not_publishable() -> None:
    assert is_publishable_sample(0) is False
