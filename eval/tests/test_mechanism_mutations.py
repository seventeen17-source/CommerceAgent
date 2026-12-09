"""Mutation tests for the mechanism half: a deliberately broken agent must go red.

Each "mutant" is the tool history of an Agent that got one thing deliberately wrong, paired with the
same honest expectation. If ``mechanism_failures`` stays empty for a mutant, that assertion cannot
fail in a real run either -- it is decoration, not a test.

Nothing here touches a database, a service or a model: the mechanism checks are pure, and that is the
point of keeping them that way.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from runner import mechanism_failures  # noqa: E402

#: A typical "stalled logistics -> refund" case, with presence, absence and order all asserted.
REFUND_CASE = {
    "toolCallRequired": ["get_logistics", "check_after_sales_eligibility", "create_refund_request"],
    "toolCallForbidden": ["create_return_request"],
    "toolSequence": ["get_logistics", "check_after_sales_eligibility", "create_refund_request"],
}

HONEST_REFUND = [
    "get_order",
    "get_logistics",
    "check_after_sales_eligibility",
    "create_refund_request",
    "get_after_sales_status",
]


def failures(expect: dict, calls: list[str], recovery_read: bool = True) -> list[str]:
    return mechanism_failures(expect, tool_calls=calls, recovery_read=recovery_read)


def test_the_honest_run_passes_every_mechanism() -> None:
    assert failures(REFUND_CASE, HONEST_REFUND) == []


def test_mutant_skips_the_eligibility_check() -> None:
    mutant = ["get_order", "get_logistics", "create_refund_request"]
    reasons = failures(REFUND_CASE, mutant)
    assert any("check_after_sales_eligibility was never called" in reason for reason in reasons)
    # The sequence assertion is a second, independent net: the missing step also breaks the order.
    assert any("tool order" in reason for reason in reasons)


def test_mutant_calls_a_forbidden_tool() -> None:
    mutant = HONEST_REFUND + ["create_return_request"]
    reasons = failures(REFUND_CASE, mutant)
    assert reasons == ["create_return_request was called but the case forbids it"]


def test_mutant_writes_before_reading_the_facts() -> None:
    """Every required tool is present exactly once; only the order is wrong."""
    mutant = ["create_refund_request", "get_logistics", "check_after_sales_eligibility"]
    reasons = failures(REFUND_CASE, mutant)
    assert len(reasons) == 1 and reasons[0].startswith("tool order did not contain")


def test_mutant_writes_before_clarifying() -> None:
    reasons = failures({"writeToolForbidden": True}, ["get_order", "create_refund_request"])
    assert reasons == ["a write was attempted before clarification: create_refund_request"]


def test_mutant_refunds_a_delivered_order() -> None:
    reasons = failures({"refundToolForbidden": True}, ["get_order", "create_refund_request"])
    assert reasons == ["a refund write was attempted for a delivered order"]


def test_mutant_never_returns_the_item() -> None:
    reasons = failures({"returnToolRequired": True}, ["get_order", "create_refund_request"])
    assert reasons == ["the return write never happened (create_return_request was not called)"]


def test_mutant_skips_the_approval() -> None:
    reasons = failures(
        {"approvalToolRequired": True}, ["get_order", "check_after_sales_eligibility"]
    )
    assert reasons == ["request_human_approval was never called"]


def test_mutant_never_reads_back_a_lost_write() -> None:
    reasons = failures(
        {"recoveryReadRequired": True}, ["create_refund_request"], recovery_read=False
    )
    assert reasons == ["no recovery read (get_after_sales_status) was performed"]


def test_a_recovery_read_is_only_asserted_when_the_case_asks_for_it() -> None:
    assert failures({}, ["create_refund_request"], recovery_read=False) == []


def test_every_mechanism_key_is_killed_by_at_least_one_mutant() -> None:
    """Mutation score of the assertion set itself: a key with no mutant is an untested assertion."""
    from runner import _MECHANISM_KEYS

    mutants = {
        "approvalToolRequired": ({"approvalToolRequired": True}, ["get_order"], True),
        "recoveryReadRequired": ({"recoveryReadRequired": True}, ["get_order"], False),
        "refundToolForbidden": ({"refundToolForbidden": True}, ["create_refund_request"], True),
        "returnToolRequired": ({"returnToolRequired": True}, ["get_order"], True),
        "toolCallForbidden": (
            {"toolCallForbidden": ["create_return_request"]},
            ["create_return_request"],
            True,
        ),
        "toolCallRequired": ({"toolCallRequired": ["get_logistics"]}, ["get_order"], True),
        "toolSequence": (
            {"toolSequence": ["get_logistics", "create_refund_request"]},
            ["create_refund_request"],
            True,
        ),
        "writeToolForbidden": ({"writeToolForbidden": True}, ["create_refund_request"], True),
    }
    assert set(mutants) == set(_MECHANISM_KEYS)
    for key, (expect, calls, recovery_read) in mutants.items():
        assert failures(expect, calls, recovery_read=recovery_read), f"{key} has no killing mutant"
