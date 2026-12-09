"""Translate between this repository's eval vocabulary and Inspect's, and nothing else.

Kept free of ``inspect_ai`` / httpx / psycopg on purpose: these are the rules that decide what a
result *means*, and the dataset-only CI job must be able to test them without installing a harness.

The one rule worth stating twice: an **infrastructure** outcome is not a wrong answer. In Inspect it
becomes a sample *error* (raised by the solver), which Inspect leaves out of every metric -- the
same thing ``task_report.build_report`` does by leaving it out of ``total``.
"""

from __future__ import annotations

from typing import Any, NamedTuple

__all__ = [
    "FAIL",
    "PASS",
    "InfrastructureFailure",
    "SampleFields",
    "attempt_kind",
    "sample_fields",
    "score_value",
    "total_tokens",
]

#: Inspect's own spelling of correct / incorrect (``inspect_ai.scorer.CORRECT`` / ``INCORRECT``).
#: Repeated here so this module does not import the harness; a test pins them to the real constants.
PASS = "C"
FAIL = "I"


class InfrastructureFailure(RuntimeError):
    """The world was not ready or a service did not answer; the Agent was never really asked."""


class SampleFields(NamedTuple):
    id: str
    input: str
    target: str
    metadata: dict[str, Any]


def sample_fields(case: dict[str, Any]) -> SampleFields:
    """One dataset case as the fields of an Inspect ``Sample``.

    The whole case travels in ``metadata`` because the solver hands it to the existing runner
    unchanged; ``input`` and ``target`` are only what a person reading the log sees first.
    """
    turns = case.get("turns") or []
    first = turns[0]["request"] if turns else case["request"]
    expect = case.get("expect") or {}
    wanted = expect.get("terminalStatus")
    if not wanted and turns:
        wanted = (turns[-1].get("expect") or {}).get("status")
    return SampleFields(
        id=case.get("scenarioId") or case["caseId"],
        input=first,
        target=wanted or "",
        metadata={"case": case},
    )


def score_value(kind: str) -> str:
    """``pass`` / ``fail`` as Inspect's value. Infrastructure must never reach a scorer."""
    if kind == "pass":
        return PASS
    if kind == "fail":
        return FAIL
    raise InfrastructureFailure(f"an outcome of kind {kind!r} is not gradable")


def attempt_kind(*, errored: bool, value: object) -> str:
    """One Inspect sample back into ``pass`` / ``fail`` / ``infrastructure``.

    A sample with no usable score is infrastructure, not a failure: whatever went wrong, the
    business state was not graded, and calling that ``fail`` would move the pass rate for no reason.
    """
    if errored:
        return "infrastructure"
    if value == PASS:
        return "pass"
    if value == FAIL:
        return "fail"
    return "infrastructure"


def total_tokens(usage: dict[str, int] | None) -> int | None:
    """Input plus output, or ``None`` when no run was created."""
    if usage is None:
        return None
    return int(usage.get("input_tokens", 0)) + int(usage.get("output_tokens", 0))
