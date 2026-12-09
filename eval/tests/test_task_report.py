"""The task-level report counts what was graded, and only that."""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from gate import classify, load
from task_report import Attempt, build_report, pass_at_k, stability_of

_WHEN = datetime(2026, 12, 1, tzinfo=UTC)


def _report(*attempts: Attempt) -> dict:
    return build_report(attempts, dataset="d.yaml", repeat=3, generated_at=_WHEN)


def test_three_attempts_of_one_case_become_one_row() -> None:
    report = _report(
        Attempt("a", 1, "pass", "ok"),
        Attempt("a", 2, "fail", "expected status COMPLETED, got SAFE_STOP"),
        Attempt("a", 3, "pass", "ok"),
    )
    (case,) = report["cases"]
    assert (case["passed"], case["total"], case["stability"]) == (2, 3, "flaky")
    assert case["attempts"][1] == {
        "attempt": 2,
        "kind": "fail",
        "detail": "expected status COMPLETED, got SAFE_STOP",
    }


def test_an_infrastructure_attempt_is_not_graded() -> None:
    """A reset that failed never asked the Agent anything, so it is not in the denominator."""
    report = _report(
        Attempt("a", 1, "pass", "ok"),
        Attempt("a", 2, "infrastructure", "reset endpoint unreachable"),
        Attempt("a", 3, "pass", "ok"),
    )
    (case,) = report["cases"]
    assert (case["passed"], case["total"], case["infrastructure"]) == (2, 2, 1)
    assert case["stability"] == "stable_pass"
    assert report["summary"]["attemptsInfrastructure"] == 1


def test_a_case_that_was_never_graded_says_so() -> None:
    report = _report(Attempt("a", 1, "infrastructure", "x"))
    assert report["cases"][0]["stability"] == "not_graded"
    assert report["cases"][0]["rate"] == 0.0


def test_stability_words() -> None:
    assert [stability_of(3, 3), stability_of(0, 3), stability_of(1, 3), stability_of(0, 0)] == [
        "stable_pass",
        "stable_fail",
        "flaky",
        "not_graded",
    ]


def test_cases_keep_dataset_order_and_the_summary_adds_up() -> None:
    report = _report(
        Attempt("b", 1, "fail", "x"),
        Attempt("a", 1, "pass", "ok"),
        Attempt("b", 2, "fail", "x"),
    )
    assert [case["scenarioId"] for case in report["cases"]] == ["b", "a"]
    assert report["summary"] == {
        "cases": 2,
        "attemptsPassed": 1,
        "attemptsGraded": 3,
        "attemptsInfrastructure": 0,
        "passAtK": 0.0,
        "casesFullyGraded": 0,
        "stable_pass": 1,
        "stable_fail": 1,
        "flaky": 0,
        "not_graded": 0,
    }


def test_pass_at_k_needs_all_attempts_not_one_lucky_run() -> None:
    """One pass inside three raises pass@1 but must not raise pass^k."""
    report = _report(
        Attempt("all", 1, "pass", "ok"),
        Attempt("all", 2, "pass", "ok"),
        Attempt("all", 3, "pass", "ok"),
        Attempt("lucky", 1, "pass", "ok"),
        Attempt("lucky", 2, "fail", "x"),
        Attempt("lucky", 3, "pass", "ok"),
    )
    assert report["summary"]["attemptsPassed"] == 5
    assert report["summary"]["attemptsGraded"] == 6
    # pass@1 would say 5/6 = 83%; pass^3 says only one of two cases held the streak.
    assert report["summary"]["passAtK"] == 0.5
    assert report["summary"]["casesFullyGraded"] == 2


def test_a_case_with_an_infrastructure_attempt_is_not_counted_as_a_failed_streak() -> None:
    """The Agent was never asked that time, so the streak is unknown rather than broken."""
    report = _report(
        Attempt("a", 1, "pass", "ok"),
        Attempt("a", 2, "infrastructure", "reset failed"),
        Attempt("a", 3, "pass", "ok"),
    )
    assert report["summary"]["passAtK"] == 0.0
    assert report["summary"]["casesFullyGraded"] == 0
    assert report["cases"][0]["stability"] == "stable_pass"


def test_pass_at_k_without_a_complete_streak_reports_no_rate() -> None:
    assert pass_at_k([{"passed": 1, "total": 1}], repeat=3) == (0.0, 0)


def test_the_gate_reads_two_task_level_reports(tmp_path: Path) -> None:
    before = _report(Attempt("a", 1, "pass", "ok"), Attempt("b", 1, "fail", "x"))
    after = _report(
        Attempt("a", 1, "fail", "x"),
        Attempt("b", 1, "pass", "ok"),
        Attempt("b", 2, "fail", "x"),
    )
    paths = []
    for name, document in (("before.json", before), ("after.json", after)):
        path = tmp_path / name
        path.write_text(json.dumps(document), encoding="utf-8")
        paths.append(path)
    buckets = classify(load(paths[0]), load(paths[1]))
    assert buckets["newly_failed"] == ["a"]
    assert buckets["flaky"] == ["b"]
