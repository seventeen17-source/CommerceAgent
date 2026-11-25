"""The one percentile definition, and the divergence that made it necessary.

Before this module there were three p95 computations for the same batch: two in ``report`` /
``understanding`` using ``round(q * (n - 1))`` and one inline in ``distributed._print_summary``
using ``int(q * n)``. On a 20-sample batch those select the 19th and 20th values, so the console and
the HTML page disagreed about the same data. The tests below lock the single definition down,
including the small-sample behaviour that makes a p99 without enough samples a lie.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "stability"))

import report as report_module
from metrics import TAIL_MIN_N, format_ms, percentile, summary
from report import _case_dict


def test_nearest_rank_returns_an_observed_value():
    values = [10, 20, 30]
    assert percentile(values, 0.50) == 20.0
    assert percentile(values, 0.95) == 30.0  # the top observation, not an interpolation


def test_small_sample_tail_is_withheld_rather_than_guessed():
    stats = summary([100, 200, 300])
    assert stats["n"] == 3
    assert stats["p99"] is None
    assert stats["max"] == 300.0
    assert format_ms(stats["p99"]) == "n/a"


def test_p99_is_not_the_maximum_only_once_there_are_enough_samples():
    # n=20 is the demo batch size: nearest-rank p99 there is the maximum in disguise.
    assert summary(list(range(1, 21)))["p99"] is None
    #   n=100: the index lands on the 99th observed value, so the tail is a real observation.
    stats = summary(list(range(1, 101)))
    assert stats["p99"] == 99.0
    assert stats["p99"] != stats["max"]


def test_floor_is_documented_not_magical():
    assert TAIL_MIN_N == 100
    assert summary(list(range(TAIL_MIN_N - 1)))["p99"] is None
    assert summary(list(range(TAIL_MIN_N)))["p99"] is not None


def test_the_report_and_the_console_used_to_disagree_on_20_samples():
    values = list(range(1, 21))
    report_style = round(0.95 * (len(values) - 1))  # 18
    console_style = int(0.95 * len(values))  # 19
    assert report_style != console_style  # this is the bug that was fixed
    assert percentile(values, 0.95) == float(values[report_style])
    assert format_ms(percentile(values, 0.95)) == "19 ms"


def test_report_cases_carry_n_and_one_definition():
    case = _case_dict(
        scenario_id="s",
        request="r",
        expect={},
        passed=2,
        total=2,
        latencies=[100, 200, 300],
        failures=[],
    )
    assert case["n"] == 3
    assert case["p95"] == 300.0
    assert case["p99"] is None
    assert not hasattr(report_module, "_percentile"), "a second definition is the bug"


def test_empty_sample_is_none_not_zero():
    assert percentile([], 0.5) is None
    assert summary([])["n"] == 0
    assert summary([])["max"] is None
    assert format_ms(None) == "n/a"


def test_fraction_outside_zero_to_one_is_rejected():
    with pytest.raises(ValueError):
        percentile([1, 2, 3], 1.5)
