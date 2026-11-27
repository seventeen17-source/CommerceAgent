"""The regression gate is a decision, so it gets tested like one."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

# The gate lives in eval/tools next to the other command-line helpers, not on the test path.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from gate import compare, load  # noqa: E402 - path set above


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


def test_an_empty_report_is_unusable(tmp_path: Path) -> None:
    path = tmp_path / "empty.json"
    path.write_text(json.dumps({"cases": []}), encoding="utf-8")
    with pytest.raises(ValueError):
        load(path)
