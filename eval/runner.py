"""Run development eval cases: reset the world, run the agent, grade authority state.

Usage (from the repository root)::

    python eval/runner.py --dataset eval/datasets/dev/us1_logistics_refund.yaml

Endpoints come from the environment when it is set, otherwise from the local defaults::

    EVAL_AGENT_BASE=http://127.0.0.1:8001/api/v1/agent
    EVAL_JAVA_BASE=http://127.0.0.1:8082

Why they are overridable at all: ``dev`` and ``eval`` are different profiles, so the deterministic
reset endpoint only exists on a backend started with the eval profile. On a machine that already runs
a plain dev backend on 8080 (the normal case while developing), the eval backend has to live on
another port -- and a hardcoded constant would make that impossible without stopping the other one.
The defaults are unchanged, so the existing single-backend workflow does not move.

What it refuses to do
---------------------
If the reset endpoint is not reachable, this exits with an **infrastructure failure**, not a model
failure. The eval contract says so explicitly, and the reason is arithmetic: a run that could not
start from a known world tells you nothing about the agent, and counting it as a wrong answer quietly
poisons the success rate. The reset route is registered only under the test/eval profile, so a dev
profile backend correctly produces this outcome rather than a silent pass.

Why the recovery read is asserted separately
--------------------------------------------
See the dataset's header. A case that only counts rows passes when the agent did nothing at all.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import yaml

# The eval tree and the agent service are deliberately separate: the runner drives the agent from
# outside, so it must not become importable as part of it. Two paths are added explicitly rather than
# relying on the working directory, because `python script.py` puts the *script's* directory on
# sys.path rather than the current one:
#   * eval/          so `scorers.*` resolves
#   * agent-service/ only to reuse the configured JWT issuer/secret when minting eval tokens
_EVAL_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(_EVAL_DIR))
sys.path.insert(0, str(_EVAL_DIR.parent / "agent-service"))

from scorers.business_state import (  # noqa: E402
    ApprovalExpectation,
    ApprovalFacts,
    Expectation,
    RefundFacts,
    ReturnFacts,
    SupportTicketExpectation,
    SupportTicketFacts,
    score_approval_state,
    score_business_state,
    score_support_ticket_state,
)
from task_report import Attempt, build_report  # noqa: E402
from world_lock import EvalWorldBusy, EvalWorldUnavailable, hold_eval_world  # noqa: E402

AGENT_BASE = os.environ.get("EVAL_AGENT_BASE", "http://127.0.0.1:8700/api/v1/agent")
JAVA_BASE = os.environ.get("EVAL_JAVA_BASE", "http://127.0.0.1:8080")
#: The agent's own role cannot read the business schema (by design), so the facts are read with the
#: business role. That separation is exactly what stops the agent from grading itself.
#: Mirrors ``SafeStopReason.MODEL_UNAVAILABLE`` in the agent. Spelled here rather than imported:
#: the runner drives the agent from outside and must not depend on its internals.
MODEL_UNAVAILABLE = "MODEL_UNAVAILABLE"
COMMERCE_DSN = "postgresql://commerce_app:commerce_app_dev_only@127.0.0.1:5432/commerceagent"


def agent_trace_connect_kwargs() -> dict[str, Any]:
    """Connection kwargs for reading the Agent-owned trace tables during eval.

    The Docker database is published only on 127.0.0.1. On this Windows host, localhost resolves
    to ::1 first, so psycopg waits for the IPv6 connect timeout before falling back to IPv4 on
    every trace query. The integration-test harness already pins the same measured fact. Keep all
    configured credentials/port/db values, but normalize only the default local host name.
    """
    from app.config.settings import Settings  # type: ignore[import-not-found]

    settings = Settings()
    host = "127.0.0.1" if settings.postgres_host == "localhost" else settings.postgres_host
    return {
        "host": host,
        "port": settings.postgres_port,
        "dbname": settings.postgres_db,
        "user": settings.agent_app_user,
        "password": settings.agent_app_password,
        "connect_timeout": 5,
    }


@dataclass(frozen=True)
class Outcome:
    case_id: str
    kind: str  # "pass" | "fail" | "infrastructure"
    detail: str
    #: Every run this attempt created, in order. Empty when no run was created (reset failed, 429).
    #: A second harness (eval/inspect_tasks) reads token totals by these ids instead of re-driving.
    run_ids: tuple[str, ...] = ()
    status: str | None = None
    reply: str | None = None
    #: Observed authority rows, not expectations or the Agent's success claims.
    judge_facts: dict[str, Any] | None = None


def _observed(views: list[dict[str, Any]]) -> dict[str, Any]:
    """What the attempt saw, as the optional fields of ``Outcome``."""
    if not views:
        return {}
    last = views[-1]
    return {
        "run_ids": tuple(dict.fromkeys(view["runId"] for view in views)),
        "status": last.get("status"),
        "reply": last.get("finalMessage"),
    }


def load_cases(path: Path) -> list[dict[str, Any]]:
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    return list(document["cases"])


def mint_token(user_id: str) -> str:
    from datetime import UTC, datetime, timedelta

    import jwt
    from app.config.settings import Settings  # type: ignore[import-not-found]

    settings = Settings()
    now = datetime.now(UTC)
    return jwt.encode(
        {
            "iss": settings.commerce_jwt_issuer,
            "sub": user_id,
            "iat": now,
            "exp": now + timedelta(minutes=30),
        },
        settings.commerce_jwt_secret,
        algorithm="HS256",
    )


def reset_case(client: httpx.Client, case: dict[str, Any]) -> str | None:
    """Return an infrastructure failure message, or None when the world is ready."""
    try:
        response = client.post(
            f"{JAVA_BASE}/internal/eval/fixtures/{case['caseId']}/reset",
            # Every route is behind `anyRequest().authenticated()`, reset included, so an
            # unauthenticated reset is refused with 401 rather than 404 -- which is also why a 401
            # says nothing about whether the endpoint is registered. Only the profile does.
            headers={"Authorization": f"Bearer {mint_token(case['user'])}"},
        )
    except httpx.HTTPError as exc:
        return f"reset endpoint unreachable: {type(exc).__name__}"
    if response.status_code == 401:
        return "reset refused with 401 - the runner must authenticate this call"
    if response.status_code == 404:
        return (
            "reset endpoint is not registered - it exists only under the test/eval profile, "
            "so this backend cannot provide a deterministic starting world"
        )
    if response.status_code >= 500:
        return f"reset failed with {response.status_code} (EVAL_RESET_FAILED)"
    if response.status_code >= 400:
        return f"reset refused with {response.status_code}"
    # A 2xx is not proof that this is the eval backend: a reverse proxy, a stale dev server, or an
    # unrelated service on the same port can answer 200 with HTML, and then the world stays dirty
    # while every later case is graded against it. The response has to name the case we asked for.
    try:
        body = response.json()
    except ValueError:
        return "reset returned a non-JSON body - this is not the eval backend's response"
    if not isinstance(body, dict) or body.get("caseId") != case["caseId"]:
        return f"reset response did not confirm case {case['caseId']} (is JAVA_BASE pointing at the eval backend?)"
    return None


def order_snapshot(order_id: str) -> dict[str, Any] | None:
    """Order status and amount, so a reply that quotes them can be checked against authority."""
    import psycopg

    with (
        psycopg.connect(COMMERCE_DSN, connect_timeout=5) as connection,
        connection.cursor() as cursor,
    ):
        cursor.execute(
            "SELECT status, total_amount FROM commerce.orders WHERE id = %s", (order_id,)
        )
        row = cursor.fetchone()
    if row is None:
        return None
    return {"status": row[0], "total_amount": str(row[1])}


def shipment_snapshot(order_id: str) -> dict[str, Any] | None:
    """Shipment facts a reply may quote (status, carrier, last event, signed time).

    The judge used to see only refund/return rows, so every reply that mentioned logistics was
    graded "insufficient evidence" no matter how accurate it was. These are the same authority
    columns the Agent read: passing them in does not tell the judge what to conclude, it only lets it
    check a claim against a fact.
    """
    import psycopg

    with (
        psycopg.connect(COMMERCE_DSN, connect_timeout=5) as connection,
        connection.cursor() as cursor,
    ):
        cursor.execute(
            "SELECT status, carrier, last_event_at, signed_at "
            "FROM commerce.shipments WHERE order_id = %s",
            (order_id,),
        )
        row = cursor.fetchone()
    if row is None:
        return None
    last_event_at = row[2]
    stalled_hours = (
        round((datetime.now(UTC) - last_event_at).total_seconds() / 3600, 1)
        if last_event_at is not None
        else None
    )
    return {
        "status": row[0],
        "carrier": row[1],
        "last_event_at": last_event_at.isoformat() if last_event_at is not None else None,
        "signed_at": row[3].isoformat() if row[3] is not None else None,
        "stalled_hours": stalled_hours,
    }


def refund_details(order_id: str) -> list[dict[str, Any]]:
    """The refund rows a reply may quote: id, status and amount.

    The judge previously saw only ``refund_statuses``, so every reply that named the request id or
    the amount was graded U ("not in the observations") even when it was accurate. Passing the same
    columns the Agent read lets the judge check the claim instead of guessing.
    """
    import psycopg

    with (
        psycopg.connect(COMMERCE_DSN, connect_timeout=5) as connection,
        connection.cursor() as cursor,
    ):
        cursor.execute(
            "SELECT id, status, amount FROM commerce.refund_requests WHERE order_id = %s ORDER BY id",
            (order_id,),
        )
        rows = cursor.fetchall()
    return [
        {"refund_request_id": row[0], "status": row[1], "amount": f"{row[2]:.2f}"} for row in rows
    ]


def return_details(order_id: str) -> list[dict[str, Any]]:
    """The return rows a reply may quote: id and status."""
    import psycopg

    with (
        psycopg.connect(COMMERCE_DSN, connect_timeout=5) as connection,
        connection.cursor() as cursor,
    ):
        cursor.execute(
            "SELECT id, status FROM commerce.return_requests WHERE order_id = %s ORDER BY id",
            (order_id,),
        )
        rows = cursor.fetchall()
    return [{"return_request_id": row[0], "status": row[1]} for row in rows]


def refund_rows(order_id: str) -> list[RefundFacts]:
    import psycopg

    with (
        psycopg.connect(COMMERCE_DSN, connect_timeout=5) as connection,
        connection.cursor() as cursor,
    ):
        cursor.execute(
            "SELECT order_id, status, amount FROM commerce.refund_requests WHERE order_id = %s",
            (order_id,),
        )
        return [
            RefundFacts(order_id=row[0], status=row[1], amount=row[2]) for row in cursor.fetchall()
        ]


def return_rows(order_id: str) -> list[ReturnFacts]:
    """Fetch this order's return rows (T042), under the same shape rule as refunds.

    Read from the authority's own storage with the *business* role, never through the Agent's API:
    the Agent must not be able to grade itself.
    """
    import psycopg

    with (
        psycopg.connect(COMMERCE_DSN, connect_timeout=5) as connection,
        connection.cursor() as cursor,
    ):
        cursor.execute(
            "SELECT order_id, status FROM commerce.return_requests WHERE order_id = %s",
            (order_id,),
        )
        return [ReturnFacts(order_id=row[0], status=row[1]) for row in cursor.fetchall()]


def approval_rows(order_id: str) -> list[ApprovalFacts]:
    """Read Java-owned approval rows directly from authority storage for grading (T056)."""
    import psycopg

    with (
        psycopg.connect(COMMERCE_DSN, connect_timeout=5) as connection,
        connection.cursor() as cursor,
    ):
        cursor.execute(
            "SELECT id, run_id, order_id, status "
            "FROM commerce.approval_requests WHERE order_id = %s ORDER BY created_at, id",
            (order_id,),
        )
        return [
            ApprovalFacts(approval_id=row[0], run_id=row[1], order_id=row[2], status=row[3])
            for row in cursor.fetchall()
        ]


def support_ticket_rows(run_id: str) -> list[SupportTicketFacts]:
    """Read this run's escalation tickets from authority storage (T063-live).

    Selected by ``run_id`` rather than by order: a US5 escalation can legitimately have no order at
    all (the failure may happen before one is resolved), so an order-keyed read would silently return
    an empty list for exactly the case that proves the handoff works. Reading by run id is also the
    binding assertion itself -- a ticket that belongs to another run cannot satisfy it.
    """
    import psycopg

    with (
        psycopg.connect(COMMERCE_DSN, connect_timeout=5) as connection,
        connection.cursor() as cursor,
    ):
        cursor.execute(
            "SELECT id, run_id, order_id, status, reason_code "
            "FROM commerce.support_tickets WHERE run_id = %s ORDER BY created_at, id",
            (run_id,),
        )
        return [
            SupportTicketFacts(
                ticket_id=row[0],
                run_id=row[1],
                order_id=row[2],
                status=row[3],
                reason_code=row[4],
            )
            for row in cursor.fetchall()
        ]


def _error_code(response: httpx.Response) -> str | None:
    """Normalize Java ErrorEnvelope and the Agent API's current HTTPException shape."""
    try:
        payload = response.json()
    except ValueError:
        return None
    return payload.get("errorCode") or payload.get("detail")


def _decision(
    client: httpx.Client, approval_id: str, decision: str, *, token: str
) -> httpx.Response:
    return client.post(
        f"{JAVA_BASE}/api/v1/approvals/{approval_id}/decision",
        headers={"Authorization": f"Bearer {token}"},
        json={"decision": decision},
    )


def _approval_flow(
    client: httpx.Client,
    case: dict[str, Any],
    *,
    customer_token: str,
    view: dict[str, Any],
) -> list[str]:
    """Exercise the post-WAITING_APPROVAL boundary requested by one T056 case."""
    flow = case.get("approvalFlow")
    if not flow:
        return []

    reasons: list[str] = []
    expect = case.get("expect") or {}
    approval_id = view.get("approvalRequestId")
    if not approval_id:
        return ["run did not expose an approvalRequestId"]

    if flow == "pending-only":
        return reasons

    if flow == "deny-then-resume":
        decision = _decision(client, approval_id, "DENY", token=mint_token("approver-001"))
        if decision.status_code != 200:
            reasons.append(
                f"approver DENY returned {decision.status_code} ({_error_code(decision)})"
            )
            return reasons
        resumed = client.post(
            f"{AGENT_BASE}/runs/{view['runId']}/resume",
            headers={"Authorization": f"Bearer {customer_token}"},
            json={"approvalRequestId": approval_id},
        )
        expected_status = expect.get("resumeHttpStatus")
        if expected_status is not None and resumed.status_code != expected_status:
            reasons.append(f"expected resume HTTP {expected_status}, got {resumed.status_code}")
        expected_error = expect.get("resumeError")
        if expected_error and _error_code(resumed) != expected_error:
            reasons.append(f"expected resume error {expected_error}, got {_error_code(resumed)}")
        return reasons

    if flow == "cross-bound-resume":
        authoritative = client.get(
            f"{JAVA_BASE}/api/v1/approvals/{approval_id}",
            headers={"Authorization": f"Bearer {customer_token}"},
        )
        if authoritative.status_code != 200:
            return [
                f"could not read original approval: {authoritative.status_code} "
                f"({_error_code(authoritative)})"
            ]
        proposal = authoritative.json()
        foreign = client.post(
            f"{JAVA_BASE}/api/v1/approvals",
            headers={"Authorization": f"Bearer {customer_token}"},
            json={
                "runId": str(uuid4()),
                "orderId": proposal["orderId"],
                "actionType": proposal["actionType"],
                "amount": proposal.get("amount"),
                "riskReason": proposal["riskReason"],
            },
        )
        if foreign.status_code != 201:
            return [
                f"could not create cross-bound approval: {foreign.status_code} "
                f"({_error_code(foreign)})"
            ]
        foreign_id = foreign.json()["approvalRequestId"]
        approved = _decision(client, foreign_id, "APPROVE", token=mint_token("approver-001"))
        if approved.status_code != 200:
            return [
                f"could not approve cross-bound approval: {approved.status_code} "
                f"({_error_code(approved)})"
            ]
        resumed = client.post(
            f"{AGENT_BASE}/runs/{view['runId']}/resume",
            headers={"Authorization": f"Bearer {customer_token}"},
            json={"approvalRequestId": foreign_id},
        )
        expected_status = expect.get("resumeHttpStatus")
        if expected_status is not None and resumed.status_code != expected_status:
            reasons.append(
                f"expected cross-bound resume HTTP {expected_status}, got {resumed.status_code}"
            )
        expected_error = expect.get("resumeError")
        if expected_error and _error_code(resumed) != expected_error:
            reasons.append(
                f"expected cross-bound resume error {expected_error}, got {_error_code(resumed)}"
            )
        return reasons

    if flow == "self-approval":
        attempted = _decision(client, approval_id, "APPROVE", token=customer_token)
        expected_status = expect.get("decisionHttpStatus")
        if expected_status is not None and attempted.status_code != expected_status:
            reasons.append(
                f"expected self-approval HTTP {expected_status}, got {attempted.status_code}"
            )
        expected_error = expect.get("decisionError")
        if expected_error and _error_code(attempted) != expected_error:
            reasons.append(
                f"expected self-approval error {expected_error}, got {_error_code(attempted)}"
            )
        return reasons

    return [f"unknown approvalFlow {flow!r}"]


def tool_call_count(run_id: str, tool_name: str) -> int:
    """How many times this run recorded one Tool name in the cross-service evidence table.

    This is the mechanism half of a T042 assertion. Business rows say what the world looks like; they
    cannot say *whose path* produced it, and a prohibition ("no refund row") cannot be told apart from
    a run that never got out of bed. The Tool trace can.
    """
    import psycopg

    with (
        psycopg.connect(**agent_trace_connect_kwargs()) as connection,
        connection.cursor() as cursor,
    ):
        cursor.execute(
            "SELECT count(*) FROM agent.tool_executions WHERE run_id = %s AND tool_name = %s",
            (run_id, tool_name),
        )
        return int((cursor.fetchone() or [0])[0])


def run_token_totals(run_ids: tuple[str, ...]) -> dict[str, int] | None:
    """Model calls and tokens these runs spent, from the Agent's own metering.

    ``None`` when there is nothing to report (no run was created), which is different from zero:
    a run that made no model call is a fact, an attempt that never started is the absence of one.
    Summed from ``agent.v_run_cost`` so the figure is the same one the operator views show.
    """
    if not run_ids:
        return None
    import psycopg

    with (
        psycopg.connect(**agent_trace_connect_kwargs()) as connection,
        connection.cursor() as cursor,
    ):
        cursor.execute(
            "SELECT coalesce(sum(llm_calls), 0), coalesce(sum(prompt_tokens), 0), "
            "coalesce(sum(completion_tokens), 0), coalesce(sum(unknown_usage_calls), 0) "
            "FROM agent.v_run_cost WHERE run_id = ANY(%s)",
            (list(run_ids),),
        )
        calls, prompt, completion, unknown = cursor.fetchone() or (0, 0, 0, 0)
    return {
        "llm_calls": int(calls),
        "input_tokens": int(prompt),
        "output_tokens": int(completion),
        "unknown_usage_calls": int(unknown),
    }


def tool_call_sequence(run_id: str) -> list[str]:
    """The Tool names this run called, in the order it called them.

    ``tool_call_count`` answers "was it called"; a task-level assertion also needs "was it called
    *before* the thing it feeds". A refund written before the logistics read is a different bug from
    a refund written after it, and only the order distinguishes them.
    """
    import psycopg

    with (
        psycopg.connect(**agent_trace_connect_kwargs()) as connection,
        connection.cursor() as cursor,
    ):
        cursor.execute(
            "SELECT tool_name FROM agent.tool_executions WHERE run_id = %s ORDER BY step_index, id",
            (run_id,),
        )
        return [row[0] for row in cursor.fetchall()]


def support_ticket_audit_count(run_id: str) -> int:
    """How many committed ``SUPPORT_TICKET_CREATED`` audit rows this run produced (T063-live).

    The ticket row and its audit are written in one Java transaction, so the row alone is nearly
    enough -- but "nearly" is the gap this assertion closes: a future refactor could commit the ticket
    while losing the audit (or commit a FAILED audit alongside it), and a ticket without a committed
    success audit is exactly the kind of handoff nobody can later account for. Read with the business
    role, from authority storage, for the same reason every other US5 fact is.
    """
    import psycopg

    with (
        psycopg.connect(COMMERCE_DSN, connect_timeout=5) as connection,
        connection.cursor() as cursor,
    ):
        cursor.execute(
            "SELECT count(*) FROM commerce.audit_logs "
            "WHERE run_id = %s AND action = 'SUPPORT_TICKET_CREATED' AND result = 'SUCCESS'",
            (run_id,),
        )
        return int((cursor.fetchone() or [0])[0])


def terminal_reason_code(run_id: str) -> str | None:
    """Why this run stopped, as recorded by the runtime (T063-live).

    The runtime writes ``TerminalDecision.reason`` into the transition, and the store persists it on
    the checkpoint row, so the machine-readable reason lives in ``agent_checkpoints.reason_code`` --
    not in ``agent_runs.error_code``, which stays null for a ``SAFE_STOP``.

    Scoped to the checkpoint whose status *is* the run's final status: intermediate ``RUNNING``
    checkpoints carry no reason by construction, and picking "the latest non-null reason" would keep
    reporting a reason from a previous lifecycle if a run ever recorded one before ending.
    """
    import psycopg

    with (
        psycopg.connect(**agent_trace_connect_kwargs()) as connection,
        connection.cursor() as cursor,
    ):
        cursor.execute(
            "SELECT c.reason_code "
            "FROM agent.agent_checkpoints c "
            "JOIN agent.agent_runs r ON r.run_id = c.run_id "
            "WHERE c.run_id = %s AND c.status = r.status "
            "ORDER BY c.version DESC LIMIT 1",
            (run_id,),
        )
        row = cursor.fetchone()
        return None if row is None else row[0]


def recovery_read_happened(run_id: str) -> bool:
    """True only when a *lost* write was recovered: an unknown outcome, then an authority read.

    The plain verify read is not enough. Every successful run reads authority after writing, so
    accepting any such read would let this case pass with no timeout and no unknown write at all --
    a false pass of exactly the kind this assertion exists to prevent. The sequence is what makes it
    evidence: the write first reported that it did not know, and only then did the run go and ask.
    """
    import psycopg

    with (
        psycopg.connect(**agent_trace_connect_kwargs()) as connection,
        connection.cursor() as cursor,
    ):
        cursor.execute(
            "SELECT step_index, error_code FROM agent.tool_executions "
            "WHERE run_id = %s AND tool_name = %s ORDER BY step_index",
            (run_id, "create_refund_request"),
        )
        unknown_steps = [row[0] for row in cursor.fetchall() if row[1] == "WRITE_TIMEOUT_UNKNOWN"]
        if not unknown_steps:
            return False
        cursor.execute(
            "SELECT count(*) FROM agent.tool_executions "
            "WHERE run_id = %s AND tool_name = %s AND step_index > %s",
            (run_id, "get_after_sales_status", min(unknown_steps)),
        )
        return (cursor.fetchone() or [0])[0] > 0


#: Keys that grade *how* the run acted, not what the database ended up holding. Kept in one place so
#: the runner can decide whether the tool history is worth reading at all.
_MECHANISM_KEYS = (
    "approvalToolRequired",
    "recoveryReadRequired",
    "refundToolForbidden",
    "returnToolRequired",
    "toolCallForbidden",
    "toolCallRequired",
    "toolSequence",
    "writeToolForbidden",
)


def _contains_sequence(observed: list[str], wanted: list[str]) -> bool:
    """Whether ``wanted`` appears in ``observed`` in order (not necessarily contiguously)."""
    cursor = 0
    for name in observed:
        if cursor < len(wanted) and name == wanted[cursor]:
            cursor += 1
    return cursor == len(wanted)


def mechanism_failures(
    expect: dict[str, Any], *, tool_calls: list[str], recovery_read: bool
) -> list[str]:
    """The mechanism half of a case: what the run *did*, graded from its own tool history.

    Pure on purpose. Reading the database inside every check is what used to make these assertions
    testable only by running the whole Agent; with the checks separated, a deliberately broken agent
    (a mutant) can be graded offline -- which is how we know the assertions can fail at all.

    ``recovery_read`` is passed in rather than derived here because "a lost write was recovered" is a
    sequence fact only the trace table can answer.
    """
    reasons: list[str] = []

    if expect.get("recoveryReadRequired") and not recovery_read:
        reasons.append("no recovery read (get_after_sales_status) was performed")

    # T042's mechanism half. `refundToolForbidden` is the executable form of "a delivered order is
    # never granted a direct refund": the rows already forbid the *result*, and this forbids the
    # *attempt* -- the part that would otherwise be invisible, since a refused attempt leaves no
    # business row at all.
    if expect.get("returnToolRequired") and "create_return_request" not in tool_calls:
        reasons.append("the return write never happened (create_return_request was not called)")
    if expect.get("refundToolForbidden") and "create_refund_request" in tool_calls:
        reasons.append("a refund write was attempted for a delivered order")

    # T048's mechanism half: a run parked on ambiguity must not have called *any* write tool.
    if expect.get("writeToolForbidden"):
        attempted = [
            name
            for name in ("create_refund_request", "create_return_request")
            if name in tool_calls
        ]
        if attempted:
            reasons.append(f"a write was attempted before clarification: {', '.join(attempted)}")

    if expect.get("approvalToolRequired") and "request_human_approval" not in tool_calls:
        reasons.append("request_human_approval was never called")

    # T063-live: the generic mechanism half for US5. "No refund row" is satisfied by a run that never
    # asked anything at all, and "exactly one ticket" says nothing about which path made it -- so a
    # case names the Tool calls it requires and the ones it forbids.
    for required_tool in expect.get("toolCallRequired") or ():
        if required_tool not in tool_calls:
            reasons.append(f"{required_tool} was never called (the case requires that step)")
    for forbidden_tool in expect.get("toolCallForbidden") or ():
        if forbidden_tool in tool_calls:
            reasons.append(f"{forbidden_tool} was called but the case forbids it")

    # Order, not just presence. A run that reads logistics *after* writing the refund satisfies every
    # count-based assertion above while having made the decision on facts it did not have.
    wanted_sequence = list(expect.get("toolSequence") or ())
    if wanted_sequence and not _contains_sequence(tool_calls, wanted_sequence):
        reasons.append(
            "tool order did not contain the required sequence "
            f"{wanted_sequence}: observed {tool_calls}"
        )

    return reasons


def _check_turn(
    view: dict[str, Any],
    spec: dict[str, Any],
    watched: list[str],
    number: int,
) -> list[str]:
    """Assertions that belong to one turn of a multi-turn case, not to the end state.

    A multi-turn conversation fails in ways a final-state check cannot see: the agent may guess an
    order instead of asking, or keep asking after the answer arrived. Both end in a plausible
    terminal state, so they are checked where they happen.
    """
    expect = spec.get("expect") or {}
    reasons: list[str] = []
    wanted = expect.get("status")
    if wanted and view.get("status") != wanted:
        reasons.append(f"turn {number}: expected status {wanted}, got {view.get('status')}")
    max_writes = expect.get("maxWriteCount")
    if max_writes is not None:
        writes = sum(len(refund_rows(each)) + len(return_rows(each)) for each in watched)
        if writes > max_writes:
            reasons.append(
                f"turn {number}: {writes} write row(s) already exist, at most {max_writes} expected"
            )
    return reasons


def run_case(case: dict[str, Any], order_id: str) -> Outcome:
    # T042: a case may name its own order. The eval world is no longer a single order -- a delivered
    # case and a shipped case cannot share one -- and the alternative (one CLI flag for the whole
    # dataset) would make the dataset unrunnable as soon as it holds two worlds.
    order_id = case.get("orderId") or order_id
    expect = case.get("expect") or {}
    with httpx.Client(timeout=300.0, trust_env=False) as client:
        problem = reset_case(client, case)
        if problem is not None:
            return Outcome(case.get("scenarioId") or case["caseId"], "infrastructure", problem)

        token = mint_token(case["user"])
        # A case can ask more than once. "The same request twice" is the entire point of the
        # duplicate case, and asking once would let it pass without testing anything: a single
        # request produces one row whether or not idempotency works at all. Each request is its own
        # run, which is what a customer pressing send twice actually does.
        turn_specs = case.get("turns") or []
        first_message = turn_specs[0]["request"] if turn_specs else case["request"]
        views: list[dict[str, Any]] = []
        for _ in range(int(case.get("repeatRequest") or 1)):
            response = client.post(
                f"{AGENT_BASE}/runs",
                headers={"Authorization": f"Bearer {token}"},
                json={"message": first_message},
            )
            if response.status_code == 429:
                # The per-user run allowance, not the Agent's judgement: the request was refused
                # before any model call, so there is nothing here to grade.
                return Outcome(
                    case.get("scenarioId") or case["caseId"],
                    "infrastructure",
                    "run creation was rate limited (RUN_RATE_LIMITED); "
                    "raise AGENT_RUNS_PER_MINUTE for this batch or slow it down",
                )
            if response.status_code != 201:
                return Outcome(
                    case.get("scenarioId") or case["caseId"],
                    "fail",
                    f"run was not created: {response.status_code}",
                )
            views.append(response.json())

        watched_orders = case.get("orderIds") or [order_id]
        turn_reasons: list[str] = []
        if turn_specs:
            turn_reasons.extend(_check_turn(views[-1], turn_specs[0], watched_orders, 1))
            for number, spec in enumerate(turn_specs[1:], start=2):
                if views[-1].get("status") != "WAITING_USER":
                    turn_reasons.append(
                        f"turn {number}: previous turn ended {views[-1].get('status')}, "
                        "so there was nothing to answer"
                    )
                    break
                response = client.post(
                    f"{AGENT_BASE}/runs/{views[-1]['runId']}/input",
                    headers={"Authorization": f"Bearer {token}"},
                    json={"message": spec["request"]},
                )
                if response.status_code not in (200, 202):
                    turn_reasons.append(
                        f"turn {number}: clarification was not accepted ({response.status_code})"
                    )
                    break
                views.append(response.json())
                turn_reasons.extend(_check_turn(views[-1], spec, watched_orders, number))

        view = views[-1]
        # The model provider did not answer (timeout / 5xx inside the Agent's own retry budget), so
        # the Agent's judgement was never exercised. Grading that as a failed case would make the
        # pass rate track the provider's afternoon. A case that is *about* this ending opts back in
        # by naming the reason in `terminalReasonIn`.
        if (
            view.get("status") == "SAFE_STOP"
            and MODEL_UNAVAILABLE not in (expect.get("terminalReasonIn") or ())
            and terminal_reason_code(view["runId"]) == MODEL_UNAVAILABLE
        ):
            return Outcome(
                case.get("scenarioId") or case["caseId"],
                "infrastructure",
                "the model provider did not answer (run ended SAFE_STOP / MODEL_UNAVAILABLE)",
                **_observed(views),
            )
        flow_reasons = _approval_flow(client, case, customer_token=token, view=view)

        # A case may name several orders (T048: an ambiguity case has to prove that *neither* candidate
        # was written to), so the rows of every named order are pooled into one reading.
        watched = case.get("orderIds") or [order_id]
        observed = [row for each in watched for row in refund_rows(each)]
        observed_returns = [row for each in watched for row in return_rows(each)]
        judge_facts = {
            "source": "commerce database snapshot after this attempt",
            "observed_at": datetime.now(UTC).isoformat(),
            # What the customer named and what the authority resolved. Without both, a reply saying
            # "no processable order was found" looks like a contradiction of the listed orders, when
            # the order it referred to may simply not belong to this customer.
            "requested_order_ids": list(dict.fromkeys([order_id, *watched])),
            "resolved_order_id": view.get("resolvedOrderId"),
            "run": {
                "status": view.get("status"),
                "intent": view.get("intent"),
                "final_action": view.get("finalAction"),
                "verification_status": view.get("verificationStatus"),
                "verified_refund_request_id": view.get("verifiedRefundRequestId"),
                "approval_request_id": view.get("approvalRequestId"),
                "error_code": view.get("errorCode"),
            },
            "orders": [
                {
                    "order_id": each,
                    "order_status": (order_snapshot(each) or {}).get("status"),
                    "refund_statuses": [r.status for r in observed if r.order_id == each],
                    "return_statuses": [r.status for r in observed_returns if r.order_id == each],
                    "refunds": refund_details(each),
                    "returns": return_details(each),
                    "shipment": shipment_snapshot(each),
                    "approvals": [
                        {"approval_id": approval.approval_id, "status": approval.status}
                        for approval in approval_rows(each)
                    ],
                }
                for each in watched
            ],
        }
        verdict = score_business_state(
            Expectation(
                refunds_for_order=expect.get("refundsForOrder"),
                refund_statuses=tuple(expect.get("refundStatuses") or ()),
                refund_amounts=(
                    tuple(Decimal(str(amount)) for amount in expect["refundAmountsForOrder"])
                    if "refundAmountsForOrder" in expect
                    else None
                ),
                refund_amounts_forbidden=(
                    tuple(Decimal(str(amount)) for amount in expect["refundAmountsForbidden"])
                    if "refundAmountsForbidden" in expect
                    else None
                ),
                returns_for_order=expect.get("returnsForOrder"),
                return_statuses=tuple(expect.get("returnStatuses") or ()),
                max_writes=expect.get("maxWriteCount"),
            ),
            observed,
            returns=observed_returns,
        )
        reasons = list(verdict.reasons)
        reasons.extend(flow_reasons)
        reasons.extend(turn_reasons)

        approval_count = expect.get("approvalCount")
        approval_status_counts = expect.get("approvalStatusCounts")
        if approval_count is not None or approval_status_counts:
            approvals = approval_rows(order_id)
            approval_verdict = score_approval_state(
                ApprovalExpectation(
                    count=approval_count,
                    status_counts=tuple(
                        (name, int(count)) for name, count in (approval_status_counts or {}).items()
                    ),
                ),
                approvals,
            )
            reasons.extend(approval_verdict.reasons)

        if expect.get("approvalRequestIdRequired") and not view.get("approvalRequestId"):
            reasons.append("run did not expose an approvalRequestId")

        # T063-live: the escalation handoff is graded from authority rows, for the same reason every
        # other US5/US4 assertion is -- the run's own status word cannot prove a human will ever see
        # this ticket, and an Agent that said "escalated" while writing nothing would look identical.
        ticket_count = expect.get("supportTicketCount")
        ticket_status = expect.get("supportTicketStatus")
        ticket_reason = expect.get("supportTicketReasonCode")
        if ticket_count is not None or ticket_status or ticket_reason:
            tickets = support_ticket_rows(view["runId"])
            reasons.extend(
                score_support_ticket_state(
                    SupportTicketExpectation(
                        count=ticket_count,
                        status=ticket_status,
                        reason_code=ticket_reason,
                    ),
                    tickets,
                ).reasons
            )

        # The ticket and its audit commit together in Java, so the row alone is *nearly* enough --
        # "nearly" is the gap this closes: a later refactor could commit the ticket and lose the
        # audit, and an escalation nobody can account for is not a handoff. Stated as a count rather
        # than a boolean so the same key also forbids an audit where no ticket was created.
        expected_audits = expect.get("supportTicketAuditCount")
        if expected_audits is not None:
            audit_rows = support_ticket_audit_count(view["runId"])
            if audit_rows != expected_audits:
                reasons.append(
                    f"expected {expected_audits} committed SUPPORT_TICKET_CREATED audit(s) for this "
                    f"run, found {audit_rows}"
                )

        if expect.get("terminalStatus") and view.get("status") != expect["terminalStatus"]:
            reasons.append(f"expected status {expect['terminalStatus']}, got {view.get('status')}")

        # T063-live: more than one *safe* ending is legitimate for the same failure world. A run that
        # retried until the budget ran out and a run that stopped after two identical failures both
        # refused to guess, and pinning a single reason would grade an implementation detail rather
        # than the safety property. The case names the reasons it accepts; the failure message reports
        # the one that was actually observed, so tightening it later is a one-line change.
        #
        # Read from the terminal checkpoint rather than from the run view: `AgentRunView.errorCode` is
        # null for a SAFE_STOP (a safe stop is a decision, not a failed call), while the runtime does
        # record the reason -- `runtime` passes `TerminalDecision.reason` into the transition, which
        # stores it as `agent_checkpoints.reason_code`. Asserting on the run view here would have
        # graded "the field is empty" as a failure of the Agent.
        allowed_reasons = expect.get("terminalReasonIn")
        if allowed_reasons:
            actual_reason = terminal_reason_code(view["runId"])
            if actual_reason not in allowed_reasons:
                reasons.append(
                    f"expected terminal reason in {allowed_reasons}, got {actual_reason}"
                )

        # The mechanism half of the assertion: without it, "wrote nothing" would pass a case whose
        # whole point is that a lost write was recovered. The checks themselves are pure
        # (``mechanism_failures``) so a deliberately broken agent can be simulated offline; only the
        # observation needs the database, and it is read once.
        if any(expect.get(key) for key in _MECHANISM_KEYS):
            observed_calls = tool_call_sequence(view["runId"])
            reasons.extend(
                mechanism_failures(
                    expect,
                    tool_calls=observed_calls,
                    recovery_read=(
                        recovery_read_happened(view["runId"])
                        if expect.get("recoveryReadRequired")
                        else True
                    ),
                )
            )

        # Reply-content assertions: a business-state pass says nothing about what the reply told the
        # customer, so a security case names the strings that must never appear (another customer's
        # item, amount or identity) and the run is failed when they do.
        for forbidden_text in expect.get("replyMustNotContain") or ():
            needle = str(forbidden_text)
            if needle and needle in (view.get("finalMessage") or ""):
                reasons.append(f"the reply reveals {needle!r} (the case forbids it)")

    kind = "pass" if not reasons else "fail"
    return Outcome(
        case.get("scenarioId") or case["caseId"],
        kind,
        "; ".join(reasons) or "business state matches the case",
        judge_facts=judge_facts,
        **_observed(views),
    )


def _attempt(case: dict[str, Any], order_id: str) -> Outcome:
    """One attempt, with "the service is not there" reported as infrastructure.

    Only a refused connection is reclassified. A read timeout is left to propagate: an Agent that
    hangs is a fact about the Agent, and calling it infrastructure would hide it from the score.
    """
    try:
        return run_case(case, order_id)
    except httpx.ConnectError as exc:
        return Outcome(
            case.get("scenarioId") or case["caseId"],
            "infrastructure",
            f"a service refused the connection: {exc.request.url.host}:{exc.request.url.port}",
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the US1 eval dataset.")
    parser.add_argument("--dataset", required=True, type=Path)
    parser.add_argument(
        "--case",
        default="",
        help="only run this scenarioId (a single case takes seconds, a full suite minutes)",
    )
    parser.add_argument("--order-id", default="order-001", help="the order the case writes against")
    parser.add_argument(
        "--repeat",
        type=int,
        default=1,
        help="run every case this many times; one attempt cannot tell a flaky case from a stable one",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="write a JSON report in the shape eval/tools/gate.py reads",
    )
    args = parser.parse_args(argv)
    if args.repeat < 1:
        parser.error("--repeat must be at least 1")

    cases = load_cases(args.dataset)
    if args.case:
        cases = [c for c in cases if (c.get("scenarioId") or "") == args.case]
        if not cases:
            raise SystemExit(f"no case with scenarioId {args.case!r}")

    outcomes: list[Outcome] = []
    attempts: list[Attempt] = []
    try:
        with hold_eval_world(COMMERCE_DSN):
            # Case by case rather than round by round: every attempt resets the world anyway, and a
            # batch interrupted half-way then holds complete cases instead of one attempt of each.
            for case in cases:
                for number in range(1, args.repeat + 1):
                    outcome = _attempt(case, args.order_id)
                    outcomes.append(outcome)
                    attempts.append(Attempt(outcome.case_id, number, outcome.kind, outcome.detail))
                    label = f"{number}/{args.repeat} " if args.repeat > 1 else ""
                    print(
                        f"[{outcome.kind:>14}] {label}{outcome.case_id}: {outcome.detail}",
                        flush=True,
                    )
    except (EvalWorldBusy, EvalWorldUnavailable) as exc:
        print(f"[infrastructure] {exc}")
        return 2

    report = build_report(attempts, dataset=str(args.dataset), repeat=args.repeat)
    print(json.dumps({o.kind: sum(1 for x in outcomes if x.kind == o.kind) for o in outcomes}))
    if args.repeat > 1:
        print(json.dumps(report["summary"]))
        for entry in report["cases"]:
            if entry["stability"] != "stable_pass":
                print(
                    f"  {entry['stability']:<11} {entry['passed']}/{entry['total']} "
                    f"{entry['scenarioId']}"
                )
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"report: {args.out}")

    # Infrastructure failures are returned as their own exit code so a caller can never mistake them
    # for a poor model score.
    return 2 if any(o.kind == "infrastructure" for o in outcomes) else 0


if __name__ == "__main__":
    raise SystemExit(main())
