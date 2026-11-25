"""Distributed eval: cases go into a Redis queue, worker processes take them, results come back.

Why this exists next to ``understanding.py``: that runner fans out with asyncio inside **one**
process, which is right for 20-90 calls but wrong for three reasons once a batch grows: every
process is a single point of failure, throughput is capped by one event loop, and a crash loses
the whole batch.

The engineering that matters here is not "put JSON in Redis". It is the hand-off: a worker must
never be able to take a task and then lose it. So the queue is the reliable-queue pattern rather
than a plain list -

    enqueue:  LPUSH tasks <task>
    worker:   BRPOPLPUSH tasks processing     # atomically moves, never drops
    success:  HSET results <id> <json>; LREM processing 1 <task>

If a worker dies between the two steps, the task is still sitting in ``processing`` and can be
re-queued by ``collect``. That is at-least-once delivery, and it is why results are keyed by task
id: running a task twice must not create two results.

Usage:
    python eval/stability/distributed.py enqueue --repeat 3
    python eval/stability/distributed.py worker        # start several of these
    python eval/stability/distributed.py collect --expect 54
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

_REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO_ROOT / "agent-service"))

from app.agent.openai_request_understanding import (  # noqa: E402
    OpenAICompatibleRequestUnderstandingModel,
)
from app.agent.request_understanding import understand_request  # noqa: E402
from app.config.settings import get_settings  # noqa: E402
from app.llm.openai_compatible import OpenAICompatibleJsonClient  # noqa: E402
from app.llm.usage import LlmUsage  # noqa: E402

TASKS_KEY = "eval:understanding:tasks"
PROCESSING_KEY = "eval:understanding:processing"
RESULTS_KEY = "eval:understanding:results"
DEFAULT_DATASET = _REPO_ROOT / "eval" / "datasets" / "dev" / "infra_understanding.yaml"


@dataclass(frozen=True)
class Task:
    task_id: str
    scenario_id: str
    request: str
    expect: dict[str, Any]
    attempt: int

    def payload(self) -> str:
        return json.dumps(
            {
                "taskId": self.task_id,
                "scenarioId": self.scenario_id,
                "request": self.request,
                "expect": self.expect,
                "attempt": self.attempt,
            },
            ensure_ascii=False,
        )

    @classmethod
    def from_payload(cls, payload: str) -> Task:
        data = json.loads(payload)
        return cls(
            task_id=data["taskId"],
            scenario_id=data["scenarioId"],
            request=data["request"],
            expect=data["expect"],
            attempt=data["attempt"],
        )


def redis_client():  # noqa: ANN201 - the type lives behind an optional dependency
    try:
        import redis as redis_module
    except ModuleNotFoundError as exc:  # pragma: no cover - environment fact
        raise SystemExit(
            "the 'redis' package is required for queue mode: uv add --dev redis"
        ) from exc
    return redis_module.Redis.from_url(
        os.environ.get("REDIS_URL", "redis://127.0.0.1:6379/0"),
        decode_responses=True,
    )


def load_cases(dataset: Path) -> list[dict[str, Any]]:
    document = yaml.safe_load(dataset.read_text(encoding="utf-8"))
    cases = document.get("cases") or []
    if not cases:
        raise SystemExit(f"{dataset} contains no cases")
    return cases


def enqueue(dataset: Path, repeat: int) -> int:
    client = redis_client()
    client.delete(TASKS_KEY, PROCESSING_KEY, RESULTS_KEY)
    count = 0
    for case in load_cases(dataset):
        scenario = case.get("scenarioId") or case["request"][:24]
        for attempt in range(1, repeat + 1):
            task = Task(
                task_id=f"{scenario}#{attempt}",
                scenario_id=scenario,
                request=case["request"],
                expect=case.get("expect") or {},
                attempt=attempt,
            )
            client.lpush(TASKS_KEY, task.payload())
            count += 1
    print(f"enqueued {count} tasks into {TASKS_KEY}")
    return count


def matches(output: dict[str, Any], expect: dict[str, Any]) -> bool:
    return all(output.get(key) == wanted for key, wanted in expect.items())


def worker_once(client: Any, *, base_url: str, api_key: Any, model: str) -> bool:
    """Take one task, run it, record it. Returns False when the queue is empty.

    The task is moved out of the queue *before* the model call, not after: with the move after, a
    crash during the call would leave the task in the queue and a second worker would duplicate it.
    """
    payload = client.brpoplpush(TASKS_KEY, PROCESSING_KEY, timeout=2)
    if payload is None:
        return False

    task = Task.from_payload(payload)
    started = time.perf_counter()
    usage: list[LlmUsage] = []
    error: str | None = None
    output: dict[str, Any] = {}
    try:
        asyncio.run(
            _run_one(task, usage, base_url, api_key, model, lambda value: output.update(value))
        )
    except Exception as exc:  # noqa: BLE001 - a failed task must be recorded, not raised
        error = f"{type(exc).__name__}: {exc}"

    record = {
        "taskId": task.task_id,
        "scenarioId": task.scenario_id,
        "request": task.request,
        "expect": task.expect,
        "output": output,
        "passed": error is None and matches(output, task.expect),
        "error": error,
        "wallMs": int((time.perf_counter() - started) * 1000),
        "usage": _usage_dict(usage[0]) if usage else None,
    }
    # Idempotent by task id: a re-delivered task overwrites its own result instead of adding one.
    client.hset(RESULTS_KEY, task.task_id, json.dumps(record, ensure_ascii=False))
    client.lrem(PROCESSING_KEY, 1, payload)
    return True


async def _run_one(
    task: Task,
    usage: list[LlmUsage],
    base_url: str,
    api_key: Any,
    model: str,
    sink: Any,
) -> None:
    async with OpenAICompatibleJsonClient(
        base_url=base_url,
        api_key=api_key,
        model_name=model,
        temperature=0.0,
        timeout_seconds=60.0,
    ) as client:
        adapter = OpenAICompatibleRequestUnderstandingModel(client, on_usage=usage.append)
        understood = await understand_request(task.request, model=adapter)
    sink(understood.model_dump(by_alias=True, mode="json"))


def _usage_dict(usage: LlmUsage) -> dict[str, Any]:
    return {
        "latencyMs": usage.latency_ms,
        "promptTokens": usage.prompt_tokens,
        "completionTokens": usage.completion_tokens,
        "raw": usage.raw_content,
    }


def run_worker(limit: int) -> None:
    settings = get_settings()
    if not settings.is_model_api_key_configured:
        raise SystemExit("MODEL_API_KEY is not configured; set it in agent-service/.env")
    client = redis_client()
    handled = 0
    while limit == 0 or handled < limit:
        if not worker_once(
            client,
            base_url=settings.model_base_url,
            api_key=settings.model_api_key,
            model=settings.model_name,
        ):
            break
        handled += 1
        print(f"worker {os.getpid()} handled {handled}", flush=True)
    print(f"worker {os.getpid()} exit after {handled} tasks")


def collect(expect: int, *, requeue: bool) -> int:
    """Wait for results, re-queue anything stranded in ``processing``, then report."""
    client = redis_client()
    deadline = time.time() + 600
    while time.time() < deadline:
        done = client.hlen(RESULTS_KEY)
        if done >= expect:
            break
        stranded = client.llen(PROCESSING_KEY)
        if stranded and client.llen(TASKS_KEY) == 0 and requeue:
            for _ in range(stranded):
                payload = client.lindex(PROCESSING_KEY, 0)
                if payload is None:
                    break
                client.lrem(PROCESSING_KEY, 1, payload)
                client.lpush(TASKS_KEY, payload)
                print(f"re-queued a stranded task: {Task.from_payload(payload).task_id}")
        time.sleep(0.5)

    records = [json.loads(value) for value in client.hvals(RESULTS_KEY)]
    pending = client.llen(TASKS_KEY) + client.llen(PROCESSING_KEY)
    print(f"results={len(records)} expected={expect} still_queued={pending}")
    if len(records) < expect:
        print("INCOMPLETE: some tasks never produced a result", file=sys.stderr)

    _print_summary(records)
    return 0 if len(records) >= expect else 1


def _print_summary(records: list[dict[str, Any]]) -> None:
    by_scenario: dict[str, list[dict[str, Any]]] = {}
    for record in records:
        by_scenario.setdefault(record["scenarioId"], []).append(record)
    latencies = [
        record["usage"]["latencyMs"]
        for record in records
        if record["usage"] and record["usage"]["latencyMs"] is not None
    ]
    latencies.sort()
    passed = sum(1 for record in records if record["passed"])
    p50 = latencies[len(latencies) // 2] if latencies else 0
    p95 = latencies[int(len(latencies) * 0.95)] if latencies else 0
    print(
        f"overall {passed}/{len(records)} = {passed / len(records):.1%}"
        if records
        else "no results"
    )
    print(f"p50={p50}ms p95={p95}ms")
    for scenario, items in sorted(by_scenario.items()):
        ok = sum(1 for item in items if item["passed"])
        print(f"  {scenario:36} {ok}/{len(items)}")


def requeue() -> int:
    """Move every task stranded in ``processing`` back to the queue.

    This is the recovery half of the reliable-queue pattern: a worker that died mid-task leaves its
    entry in ``processing``, and that entry is the only record that the task was ever taken.
    """
    client = redis_client()
    moved = 0
    while True:
        payload = client.lindex(PROCESSING_KEY, 0)
        if payload is None:
            break
        client.lrem(PROCESSING_KEY, 1, payload)
        client.lpush(TASKS_KEY, payload)
        moved += 1
        print(f"re-queued {Task.from_payload(payload).task_id}")
    print(f"re-queued {moved} tasks")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    enqueue_parser = sub.add_parser("enqueue", help="push every case x repeat into the queue")
    enqueue_parser.add_argument("--dataset", default=str(DEFAULT_DATASET))
    enqueue_parser.add_argument("--repeat", type=int, default=3)

    worker_parser = sub.add_parser("worker", help="consume tasks until the queue is empty")
    worker_parser.add_argument(
        "--limit", type=int, default=0, help="stop after N tasks (0 = no limit)"
    )

    collect_parser = sub.add_parser("collect", help="wait for results and print a summary")
    collect_parser.add_argument("--expect", type=int, required=True)
    collect_parser.add_argument(
        "--no-requeue",
        action="store_true",
        help="do not re-queue tasks stranded in the processing list",
    )

    sub.add_parser("requeue", help="move stranded tasks back to the queue")

    args = parser.parse_args(argv)
    if args.command == "enqueue":
        enqueue(Path(args.dataset), args.repeat)
        return 0
    if args.command == "worker":
        run_worker(args.limit)
        return 0
    if args.command == "requeue":
        return requeue()
    return collect(args.expect, requeue=not args.no_requeue)


if __name__ == "__main__":
    raise SystemExit(main())
