"""Tool-choice eval: given a routing context, does the model propose the right next step.

Separate from the intent eval because it measures a different hop. Intent asks "did it understand the
user"; this asks "does it pick the right evidence", and picking wrong is the more expensive mistake -
an eligibility decision made without logistics evidence is a decision made on the wrong facts.

It drives ``decide_next_evidence`` directly (no graph, no Java, no database), so a batch of 12 cases
costs seconds and cannot touch business data.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

_REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO_ROOT / "agent-service"))

from app.agent.evidence_routing import (  # noqa: E402
    EvidenceRoutingContext,
    decide_next_evidence,
)
from app.agent.openai_evidence_routing import (  # noqa: E402
    OpenAICompatibleEvidenceDecisionModel,
)
from app.config.settings import get_settings  # noqa: E402
from app.llm.openai_compatible import OpenAICompatibleJsonClient  # noqa: E402
from app.llm.usage import LlmUsage  # noqa: E402

DEFAULT_DATASET = _REPO_ROOT / "eval" / "datasets" / "dev" / "tool_choice.yaml"


@dataclass
class Attempt:
    passed: bool
    output: dict[str, Any]
    latency_ms: int
    raw: str | None = None
    error: str | None = None


@dataclass
class CaseResult:
    scenario_id: str
    context: dict[str, Any]
    expect: dict[str, Any]
    attempts: list[Attempt] = field(default_factory=list)

    @property
    def passed(self) -> int:
        return sum(1 for item in self.attempts if item.passed)

    @property
    def total(self) -> int:
        return len(self.attempts)

    @property
    def rate(self) -> float:
        return self.passed / self.total if self.total else 0.0


def matches(output: dict[str, Any], expect: dict[str, Any]) -> bool:
    for key, wanted in expect.items():
        if output.get(key) != wanted:
            return False
    return True


async def run_case(
    case: dict[str, Any], *, repeat: int, client: OpenAICompatibleJsonClient
) -> CaseResult:
    result = CaseResult(
        scenario_id=case.get("scenarioId") or "unnamed",
        context=case.get("context") or {},
        expect=case.get("expect") or {},
    )
    context = EvidenceRoutingContext.model_validate(result.context)
    for _ in range(repeat):
        captured: list[LlmUsage] = []
        adapter = OpenAICompatibleEvidenceDecisionModel(client, on_usage=captured.append)
        started = time.perf_counter()
        try:
            proposal = await decide_next_evidence(context, model=adapter)
            output = proposal.model_dump(by_alias=True, mode="json")
            result.attempts.append(
                Attempt(
                    passed=matches(output, result.expect),
                    output=output,
                    latency_ms=int((time.perf_counter() - started) * 1000),
                    raw=captured[0].raw_content if captured else None,
                )
            )
        except Exception as exc:  # noqa: BLE001 - a failed attempt is data, not a crash
            result.attempts.append(
                Attempt(
                    passed=False,
                    output={},
                    latency_ms=int((time.perf_counter() - started) * 1000),
                    error=f"{type(exc).__name__}: {exc}",
                )
            )
    return result


def print_report(results: list[CaseResult]) -> None:
    print(f"{'case':24} {'pass':>9} {'rate':>7} {'p50':>9}")
    for result in results:
        latencies = [a.latency_ms for a in result.attempts]
        print(
            f"{result.scenario_id:24} {result.passed:>4}/{result.total:<4} "
            f"{result.rate:>6.0%} {statistics.median(latencies):>7.0f}ms"
        )
    for result in results:
        for attempt in result.attempts:
            if attempt.passed:
                continue
            print(f"\nFAIL {result.scenario_id}")
            print(f"  context : {json.dumps(result.context, ensure_ascii=False)}")
            print(f"  expect  : {json.dumps(result.expect, ensure_ascii=False)}")
            print(f"  got     : {json.dumps(attempt.output, ensure_ascii=False)}")
            if attempt.error:
                print(f"  error   : {attempt.error}")
            if attempt.raw:
                print(f"  raw     : {attempt.raw}")


async def main_async(args: argparse.Namespace) -> int:
    settings = get_settings()
    if not settings.is_model_api_key_configured:
        raise SystemExit("MODEL_API_KEY is not configured; set it in agent-service/.env")

    payload = yaml.safe_load(Path(args.dataset).read_text(encoding="utf-8")) or {}
    cases = payload.get("cases") or []
    if not cases:
        raise SystemExit(f"{args.dataset} contains no cases")

    results: list[CaseResult] = []
    async with OpenAICompatibleJsonClient(
        base_url=settings.model_base_url,
        api_key=settings.model_api_key,
        model_name=settings.model_name,
        temperature=0.0,
        timeout_seconds=10.0,
        total_deadline_seconds=20.0,
        enable_thinking=settings.model_enable_thinking,
    ) as client:
        for case in cases:
            results.append(await run_case(case, repeat=args.repeat, client=client))

    print_report(results)
    total = sum(r.total for r in results)
    passed = sum(r.passed for r in results)
    print(f"\noverall {passed}/{total} = {passed / total:.1%}" if total else "no attempts")

    if args.out:
        document = {
            "dataset": _REPO_ROOT.joinpath("eval/datasets/dev/tool_choice.yaml").name,
            "model": settings.model_name,
            "repeat": args.repeat,
            "generatedAt": datetime.now(UTC).isoformat(),
            "cases": [
                {
                    "scenarioId": r.scenario_id,
                    "context": r.context,
                    "expect": r.expect,
                    "passed": r.passed,
                    "total": r.total,
                    "attempts": [
                        {"passed": a.passed, "output": a.output, "latencyMs": a.latency_ms}
                        for a in r.attempts
                    ],
                }
                for r in results
            ],
        }
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(
            json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"report: {args.out}")
    return 0 if passed == total else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", default=str(DEFAULT_DATASET))
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--out", default="")
    args = parser.parse_args(argv)
    return asyncio.run(main_async(args))


if __name__ == "__main__":
    raise SystemExit(main())
