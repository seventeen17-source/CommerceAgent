"""Repeat intent-classification requests N times and report the failure rate.

Why this exists separately from ``eval/runner.py``: every other dataset asserts *business state*
("exactly one refund row"), and those assertions can never observe this failure. The model returned
valid JSON with ``intent: UNKNOWN``, so the graph stopped before touching any business state. The
only place this failure is visible is the model's structured output itself - so this runner asserts
that, and it repeats the call because a single pass proves nothing: 1/1 is not 100% reliability.

Concurrency is a first-class option rather than a nicety: "how does latency degrade when several
users ask at once" cannot be answered sequentially, and a provider's rate limit stays invisible
until you actually cross it. Every retry is counted, because a throughput number that silently ate
retries is a lie.

It talks to the model adapter directly rather than through ``POST /runs``. That is deliberate: a run
that classifies correctly then proceeds to move money, and measuring a classifier must not create
refunds as a side effect.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import statistics
import sys
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import metrics as eval_metrics
import yaml

#: The app package uses PEP 695 type aliases (``type X = ...``), which need 3.12+. Without this
#: check the failure is a SyntaxError from deep inside an imported module, which reads like "the
#: app is broken" rather than "you are on the wrong interpreter".
if sys.version_info < (3, 12):
    raise SystemExit(
        f"this runner needs Python 3.12+ (the app uses PEP 695 aliases); "
        f"this interpreter is {sys.version.split()[0]}.\n"
        "Run it with the project environment, for example:\n"
        "  cd agent-service && uv run python ../eval/stability/understanding.py --repeat 10"
    )

#: Sibling module: the script directory is on sys.path when this file is run directly, which is the
#: only supported way to run it (``python eval/stability/understanding.py``).
from persist import persist
from ratelimit import DEFAULT_REDIS_URL, TokenBucket
from report import build_cases, write_report

#: The app package lives under ``agent-service``; this file lives at the repository's ``eval/``.
#: Bootstrapping sys.path keeps the runner runnable without installing the package, which is the
#: same reason ``agent-service/scripts/*`` are run with ``PYTHONPATH`` set.
_REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATASET = _REPO_ROOT / "eval" / "datasets" / "dev" / "infra_understanding.yaml"
sys.path.insert(0, str(_REPO_ROOT / "agent-service"))

from app.agent.openai_request_understanding import (  # noqa: E402 - path bootstrap above
    OpenAICompatibleRequestUnderstandingModel,
)
from app.agent.request_understanding import understand_request  # noqa: E402
from app.config.settings import get_settings  # noqa: E402
from app.llm.openai_compatible import (  # noqa: E402
    OpenAICompatibleJsonClient,
)
from app.llm.usage import LlmUsage  # noqa: E402

#: HTTP statuses worth retrying. 429 is the provider saying "too fast" and is the whole point of
#: running concurrently: it is invisible when calls are sequential.
_RETRYABLE = frozenset({429, 500, 502, 503, 504})


@dataclass
class Observation:
    """One attempt: what came back, what it cost, retries, and time spent waiting on the budget."""

    passed: bool
    output: dict[str, Any]
    usage: LlmUsage | None
    error: str | None = None
    retries: int = 0
    waited_s: float = 0.0


@dataclass
class CaseResult:
    scenario_id: str
    request: str
    expect: dict[str, Any]
    dataset: str = ""
    #: Who wrote the cases: ``written`` (by us), ``real-user`` (quoted from public posts), or
    #: ``external-benchmark``. A single blended pass rate hides the only distinction that matters
    #: for an accuracy claim - whether the sentences were written by the same people who tuned
    #: the prompt.
    group: str = "written"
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
    """Every declared expectation must hold.

    ``intentIn`` is the coarse assertion: "the model understood this is about a refund, whichever
    bucket it chose". The exact ``intent`` is the fine one. Keeping them apart stops a taxonomy gap
    from being reported as a comprehension failure - a distinction that only became visible once
    real user texts were in the set.
    """
    for key, wanted in expect.items():
        if key == "intentIn":
            if output.get("intent") not in wanted:
                return False
            continue
        if output.get(key) != wanted:
            return False
    return True


def _is_rate_limited(exc: BaseException) -> bool:
    """Whether the failure was the provider's 429, dug out of the client's wrapped error.

    ``OpenAICompatibleJsonClient`` deliberately collapses transport detail into one error type, so
    the status has to come from the exception chain, not from a string match on the message.
    """
    cause: BaseException | None = exc
    while cause is not None:
        if isinstance(cause, httpx.HTTPStatusError) and cause.response.status_code in _RETRYABLE:
            return True
        cause = cause.__cause__
    return False


async def attempt(
    client: OpenAICompatibleJsonClient,
    message: str,
    expect: dict[str, Any],
    *,
    max_retries: int,
    semaphore: asyncio.Semaphore,
    bucket: TokenBucket | None = None,
) -> Observation:
    """One logical attempt, waiting on the shared budget and retrying rate limits."""
    async with semaphore:
        waited = await bucket.acquire() if bucket is not None else 0.0
        retries = 0
        while True:
            captured: list[LlmUsage] = []
            adapter = OpenAICompatibleRequestUnderstandingModel(client, on_usage=captured.append)
            try:
                understood = await understand_request(message, model=adapter)
                output = understood.model_dump(by_alias=True, mode="json")
                return Observation(
                    passed=matches(output, expect),
                    output=output,
                    usage=captured[0] if captured else None,
                    retries=retries,
                    waited_s=waited,
                )
            except Exception as exc:  # noqa: BLE001 - a bad answer must be counted, not raised
                if retries < max_retries and _is_rate_limited(exc):
                    retries += 1
                    # Full jitter: concurrent workers that all back off for the same duration simply
                    # collide again at the end of it.
                    delay = random.uniform(0.2, 0.4) * (2**retries)
                    await asyncio.sleep(delay)
                    waited += delay
                    continue
                return Observation(
                    passed=False,
                    output={},
                    usage=captured[0] if captured else None,
                    error=f"{type(exc).__name__}: {exc}",
                    retries=retries,
                    waited_s=waited,
                )


def percentile(values: list[int], fraction: float) -> float:
    """The eval tool's single nearest-rank definition, kept as 0.0 for an empty sample.

    The implementation lives in :mod:`metrics` so this runner, the queue runner and the HTML
    report cannot drift apart again.
    """
    return eval_metrics.percentile(values, fraction) or 0.0


def _persist_rows(results: list[CaseResult], model_name: str, dataset: str) -> list[dict[str, Any]]:
    """One row per attempt, so "when did it get slower" is a query rather than a memory."""
    batch_id = time.strftime("%Y%m%d-%H%M%S")
    rows: list[dict[str, Any]] = []
    for result in results:
        for attempt, observation in enumerate(result.observations, start=1):
            usage = observation.usage
            rows.append(
                {
                    "batch_id": batch_id,
                    "dataset": result.dataset or Path(dataset).stem,
                    "scenario_id": result.scenario_id,
                    "attempt": attempt,
                    "model_name": usage.model_name if usage else model_name,
                    "prompt_tokens": usage.prompt_tokens if usage else None,
                    "completion_tokens": usage.completion_tokens if usage else None,
                    "latency_ms": usage.latency_ms if usage else 0,
                    "usage_source": usage.source.value if usage else "UNAVAILABLE",
                    "transport_error": usage.transport_error if usage else None,
                    "http_status": usage.http_status if usage else None,
                    "parse_error": usage.parse_error if usage else None,
                    "raw_content": usage.raw_content if usage else None,
                    "request_sha256": usage.request_sha256 if usage else None,
                    "request_chars": usage.request_chars if usage else None,
                    "request_utf8_bytes": usage.request_utf8_bytes if usage else None,
                    "attempts": usage.attempts if usage else 1,
                    "content_chars": usage.content_chars if usage else None,
                    "content_truncated": bool(usage.content_truncated) if usage else False,
                }
            )
    return rows


def _display_path(path: str) -> str:
    """Repository-relative when possible: an absolute worktree path in a report dates the run."""
    try:
        return str(Path(path).resolve().relative_to(_REPO_ROOT))
    except ValueError:
        return path


def render_markdown(
    results: list[CaseResult],
    *,
    dataset: str,
    model: str,
    workers: int,
    repeat: int,
    elapsed: float,
) -> str:
    """A report that can be read by a person, rewritten on every run.

    The JSON is for machines; this is for the question "did it get better". It is regenerated from
    scratch each time so it cannot drift from the numbers it claims to describe.
    """
    total = sum(result.total for result in results)
    passed = sum(result.passed for result in results)
    latencies = [o.usage.latency_ms for r in results for o in r.observations if o.usage]
    prompt_tokens = [o.usage.prompt_tokens or 0 for r in results for o in r.observations if o.usage]
    completion_tokens = [
        o.usage.completion_tokens or 0 for r in results for o in r.observations if o.usage
    ]
    rate = (passed / total * 100) if total else 0.0
    overall = eval_metrics.summary(latencies)
    generated = datetime.now(UTC).astimezone().strftime("%Y-%m-%d %H:%M:%S")

    lines = [
        "# 意图识别评测报告（自动生成）",
        "",
        "> 本文件由 `eval/stability/understanding.py` 在每次运行结束时整体重写，不要手工编辑。",
        "",
        "| 项 | 值 |",
        "|---|---|",
        f"| 生成时间 | {generated} |",
        f"| 模型 | `{model}` |",
        f"| 数据集 | `{dataset}` |",
        f"| 并发 / 每条次数 | {workers} workers / {repeat} 次 |",
        f"| 总耗时 | {elapsed:.1f} s |",
        "",
        "## 总览",
        "",
        "| 指标 | 值 |",
        "|---|---|",
        f"| 用例数 | {len(results)} |",
        f"| 通过 / 总数 | **{passed} / {total}** |",
        f"| 通过率 | **{rate:.1f}%** |",
        f"| p50 / p95 / p99（n={overall['n']}） | "
        f"{eval_metrics.format_ms(overall['p50'])} / {eval_metrics.format_ms(overall['p95'])} / "
        f"{eval_metrics.format_ms(overall['p99'])} |",
        f"| 平均 token（入/出） | "
        f"{statistics.mean(prompt_tokens):.0f} / {statistics.mean(completion_tokens):.0f} |",
        "",
        "## 用例明细",
        "",
        "| # | case | 请求 | 期望 | 通过 | 通过率 | n | p50 | p95 | p99 | 出 token |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]

    for index, result in enumerate(results, start=1):
        case_latencies = result.latencies()
        case_stats = eval_metrics.summary(case_latencies)
        out_tokens = [o.usage.completion_tokens or 0 for o in result.observations if o.usage]
        expect = json.dumps(result.expect, ensure_ascii=False)
        mark = "" if result.rate == 1.0 else " ⚠️"
        lines.append(
            f"| {index} | `{result.scenario_id}`{mark} | {result.request} | `{expect}` | "
            f"{result.passed}/{result.total} | {result.rate:.0%} | {case_stats['n']} | "
            f"{eval_metrics.format_ms(case_stats['p50'])} | "
            f"{eval_metrics.format_ms(case_stats['p95'])} | "
            f"{eval_metrics.format_ms(case_stats['p99'])} | "
            f"{statistics.mean(out_tokens):.0f} |"
        )

    failures = [(result, obs) for result in results for obs in result.failures()]
    lines += ["", "## 失败明细", ""]
    if not failures:
        lines.append("本次运行没有失败用例。")
    for result, observation in failures:
        lines += [
            f"### `{result.scenario_id}`（{result.passed}/{result.total} 通过）",
            "",
            f"- 请求：{result.request}",
            f"- 期望：`{json.dumps(result.expect, ensure_ascii=False)}`",
            f"- 实际：`{json.dumps(observation.output, ensure_ascii=False)}`",
        ]
        if observation.error:
            lines.append(f"- 错误：`{observation.error}`")
        if observation.usage and observation.usage.raw_content:
            lines.append(f"- 模型原话：`{observation.usage.raw_content}`")
        lines.append("")

    return "\n".join(lines)


def print_report(results: list[CaseResult], workers: int) -> None:
    print(
        f"workers={workers}  "
        f"{'case':36} {'pass':>9} {'rate':>7} {'n':>4} {'p50':>8} {'p95':>8} {'p99':>8} "
        f"{'retries':>8} {'waited':>8} {'tokens in/out':>16}"
    )
    for result in results:
        latencies = result.latencies()
        stats = eval_metrics.summary(latencies)
        prompt_tokens = [o.usage.prompt_tokens or 0 for o in result.observations if o.usage]
        completion_tokens = [o.usage.completion_tokens or 0 for o in result.observations if o.usage]
        tokens = (
            f"{statistics.mean(prompt_tokens):.0f}/{statistics.mean(completion_tokens):.0f}"
            if prompt_tokens
            else "-"
        )
        retries = sum(o.retries for o in result.observations)
        waited = sum(o.waited_s for o in result.observations)
        print(
            f"{'':10}{result.scenario_id:36} {result.passed:>4}/{result.total:<4} "
            f"{result.rate:>6.0%} {stats['n']:>4} "
            f"{eval_metrics.format_ms(stats['p50']):>8} "
            f"{eval_metrics.format_ms(stats['p95']):>8} "
            f"{eval_metrics.format_ms(stats['p99']):>8} "
            f"{retries:>8} {waited:>7.1f}s {tokens:>16}"
        )

    for result in results:
        for observation in result.failures():
            print(f"\nFAIL {result.scenario_id}")
            print(f"  request : {result.request}")
            print(f"  expect  : {json.dumps(result.expect, ensure_ascii=False)}")
            print(f"  got     : {json.dumps(observation.output, ensure_ascii=False)}")
            if observation.error:
                print(f"  error   : {observation.error}")
            if observation.usage and observation.usage.raw_content:
                print(f"  raw     : {observation.usage.raw_content}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dataset",
        action="append",
        default=[],
        help="dataset file; repeat the flag to run several and report them as one batch",
    )
    parser.add_argument("--repeat", type=int, default=10, help="attempts per case (default 10)")
    parser.add_argument(
        "--model",
        default="",
        help="model id override; lets one dataset be compared across providers/models",
    )
    parser.add_argument(
        "--timeout-seconds",
        type=float,
        default=10.0,
        help="per-attempt timeout; lower it deliberately to inject timeouts",
    )
    parser.add_argument("--case", default="", help="only run the case with this scenarioId")
    parser.add_argument("--workers", type=int, default=1, help="concurrent attempts (default 1)")
    parser.add_argument(
        "--qps",
        type=float,
        default=0.0,
        help="shared requests/second across every process using the same Redis key (0 = unlimited)",
    )
    parser.add_argument(
        "--redis-url",
        default=os.environ.get("REDIS_URL", DEFAULT_REDIS_URL),
        help="Redis for the shared budget; only read when --qps > 0",
    )
    parser.add_argument("--max-retries", type=int, default=3, help="retries on 429/5xx (default 3)")
    parser.add_argument("--out", default="", help="write a JSON report to this path")
    parser.add_argument(
        "--refresh",
        type=int,
        default=0,
        help="auto-reload the HTML page every N seconds while a batch is running (0 = off)",
    )
    parser.add_argument(
        "--no-persist",
        action="store_true",
        help="do not write these calls to agent.eval_calls",
    )
    args = parser.parse_args(argv)

    if args.workers < 1:
        raise SystemExit("--workers must be at least 1")
    if args.qps < 0:
        raise SystemExit("--qps must not be negative")

    settings = get_settings()
    if not settings.is_model_api_key_configured:
        raise SystemExit("MODEL_API_KEY is not configured; set it in agent-service/.env")

    os.environ["REDIS_URL"] = args.redis_url
    bucket: TokenBucket | None = None
    redis_client = None
    if args.qps > 0:
        bucket, redis_client = TokenBucket.from_env(key="eval:understanding:quota", rate=args.qps)

    paths = [Path(item) for item in args.dataset] or [DEFAULT_DATASET]
    dataset_label = ", ".join(_display_path(str(path)) for path in paths)
    cases: list[dict[str, Any]] = []
    for path in paths:
        payload = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        group = payload.get("group") or "written"
        for case in load_cases(path):
            # Stamped here so persistence can attribute a call to the file it came from, even when
            # one batch spans several datasets.
            cases.append({**case, "_dataset": path.stem, "_group": group})
    if args.case:
        cases = [c for c in cases if (c.get("scenarioId") or "") == args.case]
        if not cases:
            raise SystemExit(f"no case with scenarioId {args.case!r}")

    results = [
        CaseResult(
            scenario_id=case.get("scenarioId") or case["request"][:24],
            request=case["request"],
            expect=case.get("expect") or {},
            dataset=case.get("_dataset", ""),
            group=case.get("_group", "written"),
        )
        for case in cases
    ]

    async def run_all() -> float:
        semaphore = asyncio.Semaphore(args.workers)
        async with OpenAICompatibleJsonClient(
            base_url=settings.model_base_url,
            api_key=settings.model_api_key,
            model_name=args.model or settings.model_name,
            temperature=0.0,
            timeout_seconds=args.timeout_seconds,
            total_deadline_seconds=max(20.0, args.timeout_seconds * 2),
            enable_thinking=settings.model_enable_thinking,
        ) as client:
            tasks = []
            for result in results:
                for _ in range(args.repeat):
                    tasks.append(
                        attempt(
                            client,
                            result.request,
                            result.expect,
                            max_retries=args.max_retries,
                            semaphore=semaphore,
                            bucket=bucket,
                        )
                    )
            started = time.perf_counter()
            observations = await asyncio.gather(*tasks)
            elapsed = time.perf_counter() - started
        if redis_client is not None:
            await redis_client.aclose()

        index = 0
        for result in results:
            result.observations = observations[index : index + args.repeat]
            index += args.repeat

        total = len(observations)
        if total and elapsed > 0:
            print(f"elapsed {elapsed:.1f}s  throughput {total / elapsed:.2f} calls/s")
        return elapsed

    elapsed = asyncio.run(run_all())
    print_report(results, args.workers)

    # Split by who wrote the cases. The blended number flatters us: most of the suite is our own
    # sentences, so it measures "we did not break what we defined", not accuracy on real traffic.
    by_group: dict[str, list[int]] = {}
    for result in results:
        bucket = by_group.setdefault(result.group, [0, 0])
        bucket[0] += result.passed
        bucket[1] += result.total
    positives = sum(1 for r in results if (r.expect or {}).get("intent") == "REFUND_REQUEST")
    negatives = sum(1 for r in results if (r.expect or {}).get("intent") == "UNKNOWN")
    grand_total = sum(item[1] for item in by_group.values())
    if positives + negatives:
        print(
            f"\ncomposition: {positives} positive / {negatives} negative cases"
            + (
                "  <- a set this lopsided measures over-triggering, not recognition"
                if positives and positives / (positives + negatives) < 0.3
                else ""
            )
        )
    if len(by_group) > 1:
        print("\nby group (who wrote the sentences):")
        for group, (group_passed, group_total) in sorted(by_group.items()):
            share = group_total / grand_total if grand_total else 0.0
            print(
                f"  {group:20} {group_passed:>4}/{group_total:<4} = "
                f"{group_passed / group_total:>6.1%}  ({share:.0%} of attempts)"
            )

    if not args.no_persist:
        saved = persist(_persist_rows(results, args.model or settings.model_name, paths[0].stem))
        if saved:
            print(f"persisted {saved} eval calls into agent.eval_calls")

    if args.out:
        markdown = render_markdown(
            results,
            dataset=dataset_label,
            model=settings.model_name,
            workers=args.workers,
            repeat=args.repeat,
            elapsed=elapsed,
        )
        markdown_path = Path(args.out).with_suffix(".md")
        markdown_path.parent.mkdir(parents=True, exist_ok=True)
        markdown_path.write_text(markdown, encoding="utf-8")

        page_path = Path(args.out).with_suffix(".html")
        write_report(
            page_path,
            cases=build_cases(results),
            model=settings.model_name,
            dataset=dataset_label,
            detail=f"{args.workers} workers · 每条 {args.repeat} 次 · 耗时 {elapsed:.1f}s",
            refresh_seconds=args.refresh,
        )
        print(f"report: {markdown_path}")
        print(f"page:   {page_path}")
        payload = {
            "dataset": str(args.dataset),
            "model": settings.model_name,
            "repeat": args.repeat,
            "workers": args.workers,
            "generatedAt": datetime.now(UTC).isoformat(),
            "cases": [
                {
                    "scenarioId": r.scenario_id,
                    "request": r.request,
                    "passed": r.passed,
                    "total": r.total,
                    "rate": r.rate,
                    "latencyMs": r.latencies(),
                    "retries": sum(o.retries for o in r.observations),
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
        Path(args.out).write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"\nreport: {args.out}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
