"""Print what the metering tables add up to.

Two modes:

* ``python scripts/cost_report.py`` — cost and latency per model-call purpose, plus per-tool health.
* ``python scripts/cost_report.py --run <runId>`` — one run's totals.

Why a script and not an endpoint: nothing consumes this yet, and adding a route would mean a
contract change for a number whose definition may still move. A script can be deleted or rewritten
without promising anything to a client.
"""

from __future__ import annotations

import argparse
import sys
from uuid import UUID

from app.config.settings import get_settings
from app.trace.db import connection_factory_from_url
from app.trace.metrics import (
    MIN_SAMPLE_FOR_PERCENTILE,
    llm_purpose_health,
    run_cost,
    tool_health,
)


def _percentile(value: float | None, calls: int) -> str:
    """A percentile or an explicit refusal to publish one."""
    if value is None:
        return f"n/a (n={calls} < {MIN_SAMPLE_FOR_PERCENTILE})"
    return f"{value:.0f} ms"


def _print_run(run_id: UUID) -> int:
    cost = run_cost(connection_factory_from_url(get_settings().agent_database_url), run_id)
    if cost is None:
        print(f"run {run_id} not found", file=sys.stderr)
        return 1
    print(f"run      {cost.run_id}  ({cost.status})")
    print(
        f"models   {cost.llm_calls} calls, {cost.prompt_tokens} prompt + "
        f"{cost.completion_tokens} completion = {cost.total_tokens} tokens"
    )
    print(f"         latency {cost.llm_latency_ms} ms total, {cost.llm_max_ms} ms slowest")
    print(
        f"tools    {cost.tool_calls} calls, {cost.tool_failures} failed, "
        f"{cost.tool_latency_ms} ms total"
    )
    if cost.has_unknown_cost:
        print(
            f"note     {cost.unknown_usage_calls} model call(s) had no provider usage: "
            f"token totals are a lower bound"
        )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", help="print one run's totals instead of the global view")
    args = parser.parse_args(argv)

    if args.run:
        return _print_run(UUID(args.run))

    factory = connection_factory_from_url(get_settings().agent_database_url)

    print("model calls by purpose")
    print(f"  {'purpose':24} {'calls':>6} {'prompt':>8} {'completion':>11} {'p99':>20}")
    for row in llm_purpose_health(factory):
        print(
            f"  {row.purpose:24} {row.calls:>6} {row.avg_prompt_tokens:>8.0f} "
            f"{row.avg_completion_tokens:>11.0f} {_percentile(row.p99_ms, row.calls):>20}"
        )

    print()
    print("tools by call volume")
    print(f"  {'tool':32} {'calls':>6} {'ok':>8} {'avg':>9} {'p99':>20}")
    for row in tool_health(factory):
        ok = f"{row.successes}/{row.calls}"
        print(
            f"  {row.tool_name:32} {row.calls:>6} {ok:>8} {row.avg_ms:>7.0f}ms "
            f"{_percentile(row.p99_ms, row.calls):>20}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
