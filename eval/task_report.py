"""Turn task-level attempts into the report shape `eval/tools/gate.py` already reads.

Kept free of httpx / psycopg on purpose: it is pure arithmetic over outcomes, so the dataset-only
CI job can test it without the services the runner itself needs.

An **infrastructure** attempt is neither a pass nor a fail. It is counted on its own and left out of
``passed`` / ``total``: the world was not ready, so the Agent was never asked. Folding it into the
denominator would report a broken reset as a worse Agent.

Two numbers come out of the same rows, and they answer different questions:

* ``attemptsPassed / attemptsGraded`` -- **pass@1**: of the attempts that were graded, how many
  passed. With repeats, one lucky run inside three still counts.
* ``passAtK`` -- **pass^k**: of the cases that were graded exactly ``repeat`` times, how many passed
  *every* time. A case with an infrastructure attempt is left out, not counted as a failure: the
  Agent was never asked that time, so the streak is unknown rather than broken.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any, NamedTuple

__all__ = ["Attempt", "build_report", "pass_at_k", "stability_of"]


class Attempt(NamedTuple):
    scenario_id: str
    number: int
    kind: str  # "pass" | "fail" | "infrastructure"
    detail: str


def stability_of(passed: int, total: int) -> str:
    """One word for how a case behaved across its graded attempts."""
    if total <= 0:
        return "not_graded"
    if passed == total:
        return "stable_pass"
    return "stable_fail" if passed == 0 else "flaky"


def pass_at_k(cases: list[dict[str, Any]], repeat: int) -> tuple[float, int]:
    """``pass^k`` over the cases that were graded exactly ``repeat`` times.

    Only cases with a complete streak can answer "did it work every time"; a case with fewer graded
    attempts (an infrastructure error, a cancelled run) is left out of both the numerator and the
    denominator. Returns ``(rate, fully_graded_cases)``; ``(0.0, 0)`` means no case qualified.
    """
    if repeat < 1:
        raise ValueError("repeat must be at least 1")
    graded = [case for case in cases if case["total"] == repeat]
    if not graded:
        return 0.0, 0
    return sum(1 for case in graded if case["passed"] == repeat) / len(graded), len(graded)


def build_report(
    attempts: Iterable[Attempt],
    *,
    dataset: str,
    repeat: int,
    generated_at: datetime | None = None,
) -> dict[str, Any]:
    """Group attempts by case, in first-seen order, and count what was actually graded."""
    grouped: dict[str, list[Attempt]] = {}
    for attempt in attempts:
        grouped.setdefault(attempt.scenario_id, []).append(attempt)

    cases: list[dict[str, Any]] = []
    for scenario_id, items in grouped.items():
        passed = sum(1 for item in items if item.kind == "pass")
        failed = sum(1 for item in items if item.kind == "fail")
        total = passed + failed
        cases.append(
            {
                "scenarioId": scenario_id,
                "passed": passed,
                "total": total,
                "rate": (passed / total) if total else 0.0,
                "infrastructure": len(items) - total,
                "stability": stability_of(passed, total),
                "attempts": [
                    {"attempt": item.number, "kind": item.kind, "detail": item.detail}
                    for item in items
                ],
            }
        )

    pass_k, fully_graded = pass_at_k(cases, repeat)
    return {
        "dataset": dataset,
        "repeat": repeat,
        "generatedAt": (generated_at or datetime.now(UTC)).isoformat(),
        "summary": {
            "cases": len(cases),
            "attemptsPassed": sum(case["passed"] for case in cases),
            "attemptsGraded": sum(case["total"] for case in cases),
            "attemptsInfrastructure": sum(case["infrastructure"] for case in cases),
            "passAtK": pass_k,
            "casesFullyGraded": fully_graded,
            **{
                name: sum(1 for case in cases if case["stability"] == name)
                for name in ("stable_pass", "stable_fail", "flaky", "not_graded")
            },
        },
        "cases": cases,
    }
