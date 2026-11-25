"""The aggregation views, asserted against a real database.

The point of these tests is that the view and the 口径 agree: a run's totals must add the model side
and the tool side without losing one of them, and a tool with too few calls must not be handed a
P99 that is really just its maximum.
"""

from __future__ import annotations

from decimal import Decimal
from uuid import uuid4

import pytest

from app.agent.state import AgentState, EligibilitySnapshot, PrincipalContext, PrincipalRole
from app.llm.usage import LlmUsage, LlmUsageSource
from app.trace.checkpoint import RunStatus, Transition
from app.trace.db import ConnectionFactory
from app.trace.metrics import llm_purpose_health, run_cost, tool_health
from app.trace.store import PostgresRunStore

pytestmark = pytest.mark.usefixtures("connection_factory")


def build_state(**overrides: object) -> AgentState:
    values: dict[str, object] = {
        "run_id": uuid4(),
        "principal": PrincipalContext(user_id="customer-001", role=PrincipalRole.CUSTOMER),
        "user_request": "My shipment has not moved for days. Can I get a refund?",
        "intent": "LOGISTICS_REFUND",
        "resolved_order_id": "order-001",
        "eligibility": EligibilitySnapshot(
            eligible=True,
            allowed_action="REFUND_ONLY",
            max_refund_amount=Decimal("199.00"),
            approval_required=False,
            rule_code="LOGISTICS_STALLED_REFUND",
            rule_version=1,
            reason_codes=["LOGISTICS_STALLED"],
        ),
    }
    values.update(overrides)
    return AgentState.model_validate(values)


def create_run(store: PostgresRunStore, state: AgentState):
    return store.create_run(
        state=state,
        model_name="deepseek-flash",
        prompt_version="infra-v1",
        current_node="understand_request",
    )


def insert_tool_call(
    connection_factory: ConnectionFactory,
    *,
    run_id: object,
    step_index: int,
    tool_name: str,
    status: str,
    latency_ms: int,
) -> None:
    with connection_factory() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO agent.tool_executions"
                " (run_id, step_index, tool_name, risk_level, status, trace_id, latency_ms)"
                " VALUES (%s, %s, %s, 'LOW', %s, %s, %s)",
                (run_id, step_index, tool_name, status, f"local-{uuid4().hex}", latency_ms),
            )


def test_run_cost_adds_both_sides_and_flags_unknown_usage(
    connection_factory: ConnectionFactory,
) -> None:
    store = PostgresRunStore(connection_factory)
    state = build_state()
    try:
        create_run(store, state)
        store.record_llm_call(
            run_id=state.run_id,
            purpose="REQUEST_UNDERSTANDING",
            usage=LlmUsage(
                model_name="deepseek-flash",
                latency_ms=100,
                source=LlmUsageSource.PROVIDER,
                prompt_tokens=40,
                completion_tokens=10,
            ),
        )
        store.record_llm_call(
            run_id=state.run_id,
            purpose="EVIDENCE_ROUTING",
            usage=LlmUsage(
                model_name="deepseek-flash",
                latency_ms=300,
                source=LlmUsageSource.UNAVAILABLE,
            ),
        )
        insert_tool_call(
            connection_factory,
            run_id=state.run_id,
            step_index=1,
            tool_name=f"test-metrics-{uuid4().hex[:8]}",
            status="SUCCESS",
            latency_ms=50,
        )

        cost = run_cost(connection_factory, state.run_id)

        assert cost is not None
        assert cost.llm_calls == 2
        assert cost.total_tokens == 50
        assert cost.llm_latency_ms == 400
        assert cost.llm_max_ms == 300
        assert cost.unknown_usage_calls == 1
        assert cost.has_unknown_cost is True
        assert cost.tool_calls == 1
        assert cost.tool_latency_ms == 50
    finally:
        store.delete_run(state.run_id)


def test_a_run_with_tools_but_no_model_calls_is_still_a_row(
    connection_factory: ConnectionFactory,
) -> None:
    """A SAFE_STOP before the first model call is a real run, not a missing join."""
    store = PostgresRunStore(connection_factory)
    state = build_state()
    try:
        create_run(store, state)
        insert_tool_call(
            connection_factory,
            run_id=state.run_id,
            step_index=1,
            tool_name=f"test-metrics-{uuid4().hex[:8]}",
            status="TIMEOUT",
            latency_ms=5000,
        )

        cost = run_cost(connection_factory, state.run_id)

        assert cost is not None
        assert cost.llm_calls == 0
        assert cost.total_tokens == 0
        assert cost.tool_calls == 1
        assert cost.tool_failures == 1
    finally:
        store.delete_run(state.run_id)


def test_a_tool_with_too_few_calls_refuses_to_publish_a_p99(
    connection_factory: ConnectionFactory,
) -> None:
    store = PostgresRunStore(connection_factory)
    state = build_state()
    tool = f"test-metrics-{uuid4().hex[:8]}"
    try:
        create_run(store, state)
        insert_tool_call(
            connection_factory,
            run_id=state.run_id,
            step_index=1,
            tool_name=tool,
            status="SUCCESS",
            latency_ms=40,
        )
        insert_tool_call(
            connection_factory,
            run_id=state.run_id,
            step_index=2,
            tool_name=tool,
            status="ERROR",
            latency_ms=900,
        )

        row = next(item for item in tool_health(connection_factory) if item.tool_name == tool)

        assert row.calls == 2
        assert row.success_rate == 0.5
        assert row.max_ms == 900
        assert row.p99_ms is None
        assert row.insufficient_sample is True
    finally:
        store.delete_run(state.run_id)


def test_a_transport_failure_is_persisted_with_its_status_code(
    connection_factory: ConnectionFactory,
) -> None:
    """The row has to say *why* there is no answer.

    Otherwise the next 15-second outlier is a mystery again.
    """
    store = PostgresRunStore(connection_factory)
    state = build_state()
    try:
        create_run(store, state)
        store.record_llm_call(
            run_id=state.run_id,
            purpose="REQUEST_UNDERSTANDING",
            usage=LlmUsage(
                model_name="deepseek-flash",
                latency_ms=15591,
                source=LlmUsageSource.UNAVAILABLE,
                transport_error="HTTP_429",
                http_status=429,
            ),
        )

        with connection_factory() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT transport_error, http_status, parse_error, prompt_tokens"
                    " FROM agent.llm_calls WHERE run_id = %s",
                    (state.run_id,),
                )
                row = cursor.fetchone()

        assert row["transport_error"] == "HTTP_429"
        assert row["http_status"] == 429
        # Mutually exclusive with parse_error: nothing was read, so nothing failed to parse.
        assert row["parse_error"] is None
        assert row["prompt_tokens"] is None
    finally:
        store.delete_run(state.run_id)


def test_purpose_health_reports_unknown_usage_as_a_count_not_a_zero(
    connection_factory: ConnectionFactory,
) -> None:
    store = PostgresRunStore(connection_factory)
    state = build_state()
    try:
        create_run(store, state)
        store.record_llm_call(
            run_id=state.run_id,
            purpose="EVIDENCE_ROUTING",
            usage=LlmUsage(
                model_name="deepseek-flash",
                latency_ms=120,
                source=LlmUsageSource.UNAVAILABLE,
            ),
        )

        rows = {row.purpose: row for row in llm_purpose_health(connection_factory)}

        routing = rows["EVIDENCE_ROUTING"]
        assert routing.unknown_usage_calls >= 1
        assert routing.calls >= routing.unknown_usage_calls
    finally:
        store.delete_run(state.run_id)


def _answer() -> LlmUsage:
    text = '{"intent": "UNKNOWN"}'
    return LlmUsage(
        model_name="deepseek-flash",
        latency_ms=900,
        source=LlmUsageSource.PROVIDER,
        prompt_tokens=259,
        completion_tokens=125,
        raw_content=text,
        content_chars=len(text),
        provider_response_id="resp-abc",
        system_fingerprint="fp-123",
        request_sha256="a" * 64,
        request_chars=120,
        request_utf8_bytes=300,
    )


def test_the_model_answer_is_stored_next_to_its_cost(
    connection_factory: ConnectionFactory,
) -> None:
    """Without the text, "the model said UNKNOWN" is unrepeatable and therefore unattributable."""
    store = PostgresRunStore(connection_factory)
    state = build_state()
    try:
        create_run(store, state)
        store.record_llm_call(
            run_id=state.run_id,
            purpose="REQUEST_UNDERSTANDING",
            usage=_answer(),
        )

        with connection_factory() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT raw_content, content_chars, parse_error, provider_response_id,"
                    " system_fingerprint, request_sha256, request_chars, request_utf8_bytes"
                    " FROM agent.llm_calls WHERE run_id = %s",
                    (state.run_id,),
                )
                row = cursor.fetchone()

        assert row["raw_content"] == '{"intent": "UNKNOWN"}'
        assert row["content_chars"] == len('{"intent": "UNKNOWN"}')
        assert row["parse_error"] is None
        # The identity fields are what make two calls distinguishable behind one alias.
        assert row["provider_response_id"] == "resp-abc"
        assert row["system_fingerprint"] == "fp-123"
        # The request side is what makes a bad answer attributable to the model or to us.
        assert row["request_sha256"] == "a" * 64
        assert row["request_chars"] == 120
        assert row["request_utf8_bytes"] == 300
    finally:
        store.delete_run(state.run_id)


def test_compacting_a_terminal_run_retires_the_answer_but_keeps_the_numbers(
    connection_factory: ConnectionFactory,
) -> None:
    """Retention must not take the cost with it: the row is what says the call happened."""
    store = PostgresRunStore(connection_factory)
    state = build_state()
    try:
        created = create_run(store, state)
        store.record_llm_call(
            run_id=state.run_id,
            purpose="REQUEST_UNDERSTANDING",
            usage=_answer(),
        )
        store.transition(
            state.run_id,
            Transition(
                expected_version=created.version,
                status=RunStatus.COMPLETED,
                trigger="TERMINAL",
                final_action="CREATE_REFUND_REQUEST",
            ),
        )

        assert store.compact_terminal_run(state.run_id, retain_state=False, retain_tool_trace=False)

        cost = run_cost(connection_factory, state.run_id)
        assert cost is not None
        assert cost.prompt_tokens == 259
        with connection_factory() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT raw_content FROM agent.llm_calls WHERE run_id = %s",
                    (state.run_id,),
                )
                row = cursor.fetchone()
        assert row["raw_content"] is None
    finally:
        store.delete_run(state.run_id)
