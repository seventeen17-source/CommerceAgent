"""The regression gate is a decision, so it gets tested like one."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

# The gate lives in eval/tools next to the other command-line helpers, not on the test path.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from gate import classify, compare, load, main  # noqa: E402 - path set above


def _report(tmp_path: Path, name: str, cases: dict[str, tuple[int, int]]) -> Path:
    payload = {
        "cases": [
            {
                "scenarioId": scenario,
                "passed": passed,
                "total": total,
                "rate": passed / total if total else 0.0,
            }
            for scenario, (passed, total) in cases.items()
        ]
    }
    path = tmp_path / name
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_identical_reports_pass(tmp_path: Path) -> None:
    cases = {"a": (3, 3), "b": (2, 3)}
    baseline = load(_report(tmp_path, "b.json", cases))
    current = load(_report(tmp_path, "c.json", cases))
    assert compare(baseline, current) == []


def test_noise_does_not_count_as_regression(tmp_path: Path) -> None:
    """3/3 -> 2/3 happens by chance; a gate that fails on it gets ignored."""
    baseline = load(_report(tmp_path, "b.json", {"a": (3, 3)}))
    current = load(_report(tmp_path, "c.json", {"a": (2, 3)}))
    assert compare(baseline, current) == []


def test_a_case_falling_far_is_a_regression(tmp_path: Path) -> None:
    baseline = load(_report(tmp_path, "b.json", {"a": (3, 3)}))
    current = load(_report(tmp_path, "c.json", {"a": (0, 3)}))
    reasons = compare(baseline, current)
    assert any("regressed" in reason for reason in reasons)


def test_a_case_missing_entirely_is_a_regression(tmp_path: Path) -> None:
    baseline = load(_report(tmp_path, "b.json", {"a": (3, 3)}))
    current = load(_report(tmp_path, "c.json", {"other": (3, 3)}))
    reasons = compare(baseline, current)
    assert any("regressed" in reason for reason in reasons)


def test_every_case_lands_in_exactly_one_bucket(tmp_path: Path) -> None:
    baseline = load(
        _report(
            tmp_path,
            "b.json",
            {
                "fixed": (0, 3),
                "broken": (3, 3),
                "stuck": (0, 3),
                "wobbly": (3, 3),
                "fine": (3, 3),
                "gone": (3, 3),
            },
        )
    )
    current = load(
        _report(
            tmp_path,
            "c.json",
            {
                "fixed": (3, 3),
                "broken": (0, 3),
                "stuck": (0, 3),
                "wobbly": (2, 3),
                "fine": (3, 3),
                "new": (3, 3),
            },
        )
    )
    assert classify(baseline, current) == {
        "newly_failed": ["broken"],
        "newly_passed": ["fixed"],
        "still_failing": ["stuck"],
        "flaky": ["wobbly"],
        "still_passing": ["fine"],
        "added": ["new"],
        "removed": ["gone"],
    }


def test_a_flaky_baseline_that_now_always_fails_is_newly_failed(tmp_path: Path) -> None:
    baseline = load(_report(tmp_path, "b.json", {"a": (1, 3)}))
    current = load(_report(tmp_path, "c.json", {"a": (0, 3)}))
    assert classify(baseline, current)["newly_failed"] == ["a"]


def test_one_attempt_per_case_can_never_show_flaky(tmp_path: Path) -> None:
    """With repeat=1 a case is 0/1 or 1/1; the bucket stays empty rather than guessing."""
    baseline = load(_report(tmp_path, "b.json", {"a": (1, 1), "b": (0, 1)}))
    current = load(_report(tmp_path, "c.json", {"a": (0, 1), "b": (1, 1)}))
    buckets = classify(baseline, current)
    assert buckets["flaky"] == []
    assert buckets["newly_failed"] == ["a"]
    assert buckets["newly_passed"] == ["b"]


def test_the_diff_is_written_without_changing_the_decision(tmp_path: Path) -> None:
    baseline = _report(tmp_path, "b.json", {"a": (3, 3), "b": (3, 3)})
    current = _report(tmp_path, "c.json", {"a": (3, 3), "b": (2, 3)})
    out = tmp_path / "diff.json"
    exit_code = main(
        [
            "--baseline",
            str(baseline),
            "--current",
            str(current),
            "--max-drop",
            "50",
            "--diff-out",
            str(out),
        ]
    )
    assert exit_code == 0
    assert json.loads(out.read_text(encoding="utf-8"))["flaky"] == ["b"]


def test_an_empty_report_is_unusable(tmp_path: Path) -> None:
    path = tmp_path / "empty.json"
    path.write_text(json.dumps({"cases": []}), encoding="utf-8")
    with pytest.raises(ValueError):
        load(path)
