"""把两张计量表读成能对外说的数字。

事实在 SQL 视图里（``agent.v_run_cost``、``agent.v_llm_purpose_health``、
``agent.v_tool_health``），口径在这个模块：哪些行算数、样本量多少才允许报分位数。

为什么口径不放进视图：视图很便宜，第二个消费方（评测脚本、将来的网关看板）会直接查它；
两边各算一份 "P99" 是仪表盘和告警对不上的经典起点，而对不上的时候没人能说清谁是对的。

这个模块不写库、不改状态、不碰业务。它是只读的。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from app.trace.db import ConnectionFactory

__all__ = [
    "MIN_SAMPLE_FOR_PERCENTILE",
    "PurposeHealth",
    "RunCost",
    "ToolHealth",
    "is_publishable_sample",
    "llm_purpose_health",
    "run_cost",
    "tool_health",
]

#: 报分位数所需的最小样本量。
#:
#: 20 不是一个统计上严谨的门槛，而是一条"别自欺"的线：n=3 时 P99 就是最大值，把它写成 P99
#: 会让读者以为是分布性质。低于这个数时返回值里 ``p99_ms`` 是 ``None`` 且
#: ``insufficient_sample`` 为真——让调用方显式处理"还不知道"，而不是拿一个看起来精确的数。
MIN_SAMPLE_FOR_PERCENTILE = 20


def is_publishable_sample(calls: int) -> bool:
    """Whether this many observations justify quoting a percentile.

    Public because it is the one rule a caller must be able to point at when they ask "why is there
    no P99 here".
    """
    return calls >= MIN_SAMPLE_FOR_PERCENTILE


@dataclass(frozen=True)
class RunCost:
    """一条 run 的模型侧与工具侧总账。"""

    run_id: UUID
    status: str
    llm_calls: int
    prompt_tokens: int
    completion_tokens: int
    llm_latency_ms: int
    llm_max_ms: int
    unknown_usage_calls: int
    tool_calls: int
    tool_failures: int
    tool_latency_ms: int

    @property
    def total_tokens(self) -> int:
        """模型侧总 token。``unknown_usage_calls > 0`` 时这是一个下界，不是全量。"""
        return self.prompt_tokens + self.completion_tokens

    @property
    def has_unknown_cost(self) -> bool:
        """是否有调用没拿到 provider 的 usage。有的话总成本只能当下界读。"""
        return self.unknown_usage_calls > 0


@dataclass(frozen=True)
class ToolHealth:
    """一个工具的调用量、成功数与延迟分布。"""

    tool_name: str
    calls: int
    successes: int
    failures: int
    avg_ms: float
    max_ms: int
    p99_ms: float | None
    insufficient_sample: bool

    @property
    def success_rate(self) -> float:
        return self.successes / self.calls if self.calls else 0.0


@dataclass(frozen=True)
class PurposeHealth:
    """一类模型调用的成本与延迟分布。"""

    purpose: str
    calls: int
    avg_prompt_tokens: float
    avg_completion_tokens: float
    p99_ms: float | None
    unknown_usage_calls: int
    insufficient_sample: bool


def run_cost(connection_factory: ConnectionFactory, run_id: UUID) -> RunCost | None:
    """Read one run's totals, or ``None`` when the run does not exist."""
    with connection_factory() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT run_id, status, llm_calls, prompt_tokens, completion_tokens,
                       llm_latency_ms, llm_max_ms, unknown_usage_calls,
                       tool_calls, tool_failures, tool_latency_ms
                FROM agent.v_run_cost
                WHERE run_id = %s
                """,
                (run_id,),
            )
            row = cursor.fetchone()
    if row is None:
        return None
    return RunCost(
        run_id=row["run_id"],
        status=row["status"],
        llm_calls=int(row["llm_calls"]),
        prompt_tokens=int(row["prompt_tokens"]),
        completion_tokens=int(row["completion_tokens"]),
        llm_latency_ms=int(row["llm_latency_ms"]),
        llm_max_ms=int(row["llm_max_ms"]),
        unknown_usage_calls=int(row["unknown_usage_calls"]),
        tool_calls=int(row["tool_calls"]),
        tool_failures=int(row["tool_failures"]),
        tool_latency_ms=int(row["tool_latency_ms"]),
    )


def tool_health(connection_factory: ConnectionFactory) -> list[ToolHealth]:
    """Every tool that has ever been called, most-called first."""
    with connection_factory() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT tool_name, calls, successes, failures, avg_ms, max_ms, p99_ms
                FROM agent.v_tool_health
                ORDER BY calls DESC, tool_name
                """
            )
            rows = cursor.fetchall()
    return [_tool_health(row) for row in rows]


def llm_purpose_health(connection_factory: ConnectionFactory) -> list[PurposeHealth]:
    """Cost and latency per model-call purpose, busiest first."""
    with connection_factory() as connection:
        with connection.cursor() as cursor:
            cursor.execute(
                """
                SELECT purpose, calls, avg_prompt_tokens, avg_completion_tokens,
                       p99_ms, unknown_usage_calls
                FROM agent.v_llm_purpose_health
                ORDER BY calls DESC, purpose
                """
            )
            rows = cursor.fetchall()
    return [_purpose_health(row) for row in rows]


def _tool_health(row: dict[str, Any]) -> ToolHealth:
    calls = int(row["calls"])
    enough = is_publishable_sample(calls)
    return ToolHealth(
        tool_name=str(row["tool_name"]),
        calls=calls,
        successes=int(row["successes"]),
        failures=int(row["failures"]),
        avg_ms=float(row["avg_ms"]),
        max_ms=int(row["max_ms"]),
        p99_ms=float(row["p99_ms"]) if enough else None,
        insufficient_sample=not enough,
    )


def _purpose_health(row: dict[str, Any]) -> PurposeHealth:
    calls = int(row["calls"])
    enough = is_publishable_sample(calls)
    return PurposeHealth(
        purpose=str(row["purpose"]),
        calls=calls,
        avg_prompt_tokens=float(row["avg_prompt_tokens"]),
        avg_completion_tokens=float(row["avg_completion_tokens"]),
        p99_ms=float(row["p99_ms"]) if enough else None,
        unknown_usage_calls=int(row["unknown_usage_calls"]),
        insufficient_sample=not enough,
    )
