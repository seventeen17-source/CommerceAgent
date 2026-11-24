"""Repeat one intent-classification request N times and report the failure rate.

Why this exists separately from ``eval/runner.py``: every other dataset asserts *business state*
("exactly one refund row"), and those assertions can never observe this failure. The model returned
valid JSON with ``intent: UNKNOWN``, so the graph stopped before touching any business state. The only
place this failure is visible is the model's structured output itself - so this runner asserts that,
and it repeats the call because a single pass proves nothing: 1/1 is not 100% reliability.

It talks to the model adapter directly rather than through ``POST /runs``. That is deliberate: a run
that classifies correctly then proceeds to move money, and measuring a classifier must not create
refunds as a side effect. The production path is covered by the two runs that reproduced the failure;
this runner answers "how often", which is the question the production runs cannot answer.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

#: The app package lives under ``agent-service``; this file lives at the repository's ``eval/``.
#: Bootstrapping sys.path here keeps the runner runnable without installing the package, which is the
#: same reason ``agent-service/scripts/*`` are run with ``PYTHONPATH`` set.
_REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO_ROOT / "agent-service"))

from app.agent.openai_request_understanding import (  # noqa: E402 - path bootstrap above
    OpenAICompatibleRequestUnderstandingModel,
)
from app.agent.request_understanding import understand_request  # noqa: E402
from app.config.settings import get_settings  # noqa: E402
from app.llm.openai_compatible import OpenAICompatibleJsonClient  # noqa: E402
from app.llm.usage import LlmUsage  # noqa: E402


@dataclass
class Observation:
    """One attempt: what came back, and what it cost."""

    passed: bool
    output: dict[str, Any]
    usage: LlmUsage | None
    error: str | None = None


@dataclass
class CaseResult:
    scenario_id: str
    request: str
    observations: list[Observation] = field(default_factory=list)

    @property
    def passed(self) -> int:
        return sum(1 for item in self.observations if item.passed)

    @property
    def total(self) -> int:
        return len(self.observations)

    @property
    def rate(self) -> float:
        return self.passed / self.total if self.total else 0.0

    def latencies(self) -> list[int]:
        return [o.usage.latency_ms for o in self.observations if o.usage is not None]

    def failures(self) -> list[Observation]:
        return [o for o in self.observations if not o.passed]


def load_cases(path: Path) -> list[dict[str, Any]]:
    with path.open("r", encoding="utf-8") as handle:
        document = yaml.safe_load(handle)
    cases = document.get("cases") or []
    if not cases:
        raise SystemExit(f"{path} contains no cases")
    return cases


def matches(output: dict[str, Any], expect: dict[str, Any]) -> bool:
    """Every declared expectation must hold. Absent keys are not asserted."""
    for key, wanted in expect.items():
        if output.get(key) != wanted:
            return False
    return True


async def observe(
    message: str,
    expect: dict[str, Any],
    *,
    repeat: int,
    model_name: str,
    base_url: str,
    api_key: Any,
) -> CaseResult:
    result = CaseResult(scenario_id="", request=message)
    async with OpenAICompatibleJsonClient(
        base_url=base_url,
        api_key=api_key,
        model_name=model_name,
        temperature=0.0,
        timeout_seconds=60.0,
    ) as client:
        for _ in range(repeat):
            captured: list[LlmUsage] = []
            adapter = OpenAICompatibleRequestUnderstandingModel(client, on_usage=captured.append)
            try:
                understood = await understand_request(message, model=adapter)
                output = understood.model_dump(by_alias=True, mode="json")
                result.observations.append(
                    Observation(
                        passed=matches(output, expect),
                        output=output,
                        usage=captured[0] if captured else None,
                    )
                )
            except Exception as exc:  # noqa: BLE001 - a bad answer must be counted, not raised
                result.observations.append(
                    Observation(
                        passed=False,
                        output={},
                        usage=captured[0] if captured else None,
                        error=f"{type(exc).__name__}: {exc}",
                    )
                )
    return result


def percentile(values: list[int], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, int(round(fraction * (len(ordered) - 1))))
    return float(ordered[index])


def print_report(results: list[CaseResult]) -> None:
    print(f"{'case':40} {'pass':>9} {'rate':>7} {'p50':>8} {'p95':>8} {'tokens in/out':>16}")
    for result in results:
        latencies = result.latencies()
        prompt_tokens = [o.usage.prompt_tokens or 0 for o in result.observations if o.usage]
        completion_tokens = [o.usage.completion_tokens or 0 for o in result.observations if o.usage]
        tokens = (
            f"{statistics.mean(prompt_tokens):.0f}/{statistics.mean(completion_tokens):.0f}"
            if prompt_tokens
            else "-"
        )
        print(
            f"{result.scenario_id:40} {result.passed:>4}/{result.total:<4} "
            f"{result.rate:>6.0%} {percentile(latencies, 0.50):>7.0f}ms "
            f"{percentile(latencies, 0.95):>7.0f}ms {tokens:>16}"
        )

    for result in results:
        for observation in result.failures():
            print(f"\nFAIL {result.scenario_id}")
            print(f"  request : {result.request}")
            print(f"  expected: (see dataset)")
            print(f"  got     : {json.dumps(observation.output, ensure_ascii=False)}")
            if observation.error:
                print(f"  error   : {observation.error}")
            if observation.usage and observation.usage.raw_content:
                print(f"  raw     : {observation.usage.raw_content}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dataset",
        default=str(_REPO_ROOT / "eval" / "datasets" / "dev" / "infra_understanding.yaml"),
    )
    parser.add_argument("--repeat", type=int, default=10, help="attempts per case (default 10)")
    parser.add_argument("--case", default="", help="only run the case with this scenarioId")
    parser.add_argument("--out", default="", help="write a JSON report to this path")
    args = parser.parse_args(argv)

    settings = get_settings()
    if not settings.is_model_api_key_configured:
        raise SystemExit("MODEL_API_KEY is not configured; set it in agent-service/.env")

    cases = load_cases(Path(args.dataset))
    if args.case:
        cases = [c for c in cases if (c.get("scenarioId") or "") == args.case]
        if not cases:
            raise SystemExit(f"no case with scenarioId {args.case!r}")
    results: list[CaseResult] = []

    async def run_all() -> None:
        for case in cases:
            result = await observe(
                case["request"],
                case.get("expect") or {},
                repeat=args.repeat,
                model_name=settings.model_name,
                base_url=settings.model_base_url,
                api_key=settings.model_api_key,
            )
            result.scenario_id = case.get("scenarioId") or case["request"][:24]
            results.append(result)

    asyncio.run(run_all())
    print_report(results)

    if args.out:
        payload = {
            "dataset": str(args.dataset),
            "model": settings.model_name,
            "repeat": args.repeat,
            "generatedAt": datetime.now(UTC).isoformat(),
            "cases": [
                {
                    "scenarioId": r.scenario_id,
                    "request": r.request,
                    "passed": r.passed,
                    "total": r.total,
                    "rate": r.rate,
                    "latencyMs": r.latencies(),
                    "failures": [
                        {
                            "output": o.output,
                            "error": o.error,
                            "raw": o.usage.raw_content if o.usage else None,
                        }
                        for o in r.failures()
                    ],
                }
                for r in results
            ],
        }
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\nreport: {args.out}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
