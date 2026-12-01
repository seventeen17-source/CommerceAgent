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
from metrics import format_ms, summary  # noqa: E402 - path bootstrap for the eval package
from persist import persist  # noqa: E402
from report import build_cases_from_records, write_report  # noqa: E402

TASKS_KEY = "eval:understanding:tasks"
PROCESSING_KEY = "eval:understanding:processing"
RESULTS_KEY = "eval:understanding:results"
#: When each in-flight task was taken. Keyed by the payload itself, which is unique per task.
STARTED_KEY = "eval:understanding:started"
#: Which batch a task belongs to, so results can be grouped after the fact.
BATCH_KEY = "eval:understanding:batch"
#: Tasks that will not be retried again: unreadable on arrival, or rejected too many times.
#: A list of the raw payloads, so an operator can read the exact text that failed.
DEAD_KEY = "eval:understanding:dead"
#: How many times an in-flight task was reclaimed. The counter is what turns "it keeps coming back"
#: into "it has come back three times and must stop".
REJECTS_KEY = "eval:understanding:rejects"
#: Past this many reclaims a task is poisoned, not slow.
MAX_REJECTS = 3

#: Move every task in ``processing`` whose claim is older than the timeout.
#:
#: One Lua call rather than a loop of LREM/LPUSH, because a reclaim that is not atomic can move a
#: task that a worker has just finished - and then the task runs twice for no reason. A task with no
#: recorded start time counts as stale: the only way that happens is a worker dying between the move
#: and the timestamp, which is exactly the case this exists for.
#:
#: A task that comes back ``MAX_REJECTS`` times is dead, not unlucky. Retrying it forever is how a
#: poison message quietly eats the whole batch's throughput, so the counter and the dead list are
#: written in the same atomic step as the move - a "retry" that cannot count its retries has no
#: stopping condition.
_RECLAIM_LUA = """
local processing = KEYS[1]
local started = KEYS[2]
local tasks = KEYS[3]
local rejects = KEYS[4]
local dead = KEYS[5]
local now = tonumber(ARGV[1])
local timeout = tonumber(ARGV[2])
local max_rejects = tonumber(ARGV[3])
local moved = 0
local killed = 0
for _, payload in ipairs(redis.call('LRANGE', processing, 0, -1)) do
    local claimed = redis.call('HGET', started, payload)
    if (not claimed) or (now - tonumber(claimed) > timeout) then
        local count = redis.call('HINCRBY', rejects, payload, 1)
        redis.call('LREM', processing, 1, payload)
        redis.call('HDEL', started, payload)
        if count > max_rejects then
            redis.call('RPUSH', dead, payload)
            redis.call('HDEL', rejects, payload)
            killed = killed + 1
        else
            redis.call('LPUSH', tasks, payload)
        end
        moved = moved + 1
    end
end
return {moved, killed}
"""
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


def enqueue(datasets: list[Path], repeat: int) -> int:
    client = redis_client()
    client.delete(TASKS_KEY, PROCESSING_KEY, RESULTS_KEY, STARTED_KEY)
    client.set(BATCH_KEY, time.strftime("%Y%m%d-%H%M%S"))
    count = 0
    for dataset in datasets:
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


def worker_once(
    client: Any,
    *,
    base_url: str,
    api_key: Any,
    model: str,
    enable_thinking: bool | None = None,
) -> bool:
    """Take one task, run it, record it. Returns False when the queue is empty.

    The task is moved out of the queue *before* the model call, not after: with the move after, a
    crash during the call would leave the task in the queue and a second worker would duplicate it.
    """
    payload = client.brpoplpush(TASKS_KEY, PROCESSING_KEY, timeout=2)
    if payload is None:
        return False
    # Stamped immediately after the move. The window between the two is the only window in which a
    # crash leaves a task without a claim time - and reclaim treats that as stale on purpose.
    client.hset(STARTED_KEY, payload, int(time.time()))

    try:
        task = Task.from_payload(payload)
    except (json.JSONDecodeError, KeyError, TypeError) as exc:
        # A payload we cannot read fails the same way on every redelivery, so it goes straight to
        # the dead list: retrying it is a slow loop, not a recovery.
        client.rpush(DEAD_KEY, payload)
        client.lrem(PROCESSING_KEY, 1, payload)
        client.hdel(STARTED_KEY, payload)
        print(f"dead letter: unreadable payload ({type(exc).__name__})", file=sys.stderr)
        return True
    started = time.perf_counter()
    usage: list[LlmUsage] = []
    error: str | None = None
    output: dict[str, Any] = {}
    try:
        asyncio.run(
            _run_one(
                task,
                usage,
                base_url,
                api_key,
                model,
                lambda value: output.update(value),
                enable_thinking,
            )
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
    client.hdel(STARTED_KEY, payload)

    usage = usage[0] if usage else None
    persist(
        [
            {
                "batch_id": client.get(BATCH_KEY) or "queue",
                "dataset": "infra_understanding",
                "scenario_id": task.scenario_id,
                "attempt": task.attempt,
                "model_name": usage.model_name if usage else model,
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
        ]
    )
    return True


async def _run_one(
    task: Task,
    usage: list[LlmUsage],
    base_url: str,
    api_key: Any,
    model: str,
    sink: Any,
    enable_thinking: bool | None = None,
) -> None:
    async with OpenAICompatibleJsonClient(
        base_url=base_url,
        api_key=api_key,
        model_name=model,
        temperature=0.0,
        timeout_seconds=10.0,
        total_deadline_seconds=20.0,
        enable_thinking=enable_thinking,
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
            enable_thinking=settings.model_enable_thinking,
        ):
            break
        handled += 1
        print(f"worker {os.getpid()} handled {handled}", flush=True)
    print(f"worker {os.getpid()} exit after {handled} tasks")


def collect(expect: int, *, reclaim_after: int, out: Path | None, refresh: int) -> int:
    """Wait for results, reclaim abandoned tasks, then report."""
    client = redis_client()
    deadline = time.time() + 600
    while time.time() < deadline:
        done = client.hlen(RESULTS_KEY)
        if done >= expect:
            break
        if reclaim_after > 0 and client.llen(PROCESSING_KEY):
            # The old gate was "only when the task queue is empty". That is right for a finite
            # batch and wrong for a queue that never drains: a poisoned task would wait forever
            # for a moment that never comes. The timeout is the trigger; the queue length is not.
            moved, killed = _reclaim(client, reclaim_after)
            if moved:
                print(f"reclaimed {moved} abandoned task(s) after {reclaim_after}s")
            if killed:
                print(f"dead lettered {killed} task(s) after {MAX_REJECTS} reclaims")
        time.sleep(0.5)

    records = [json.loads(value) for value in client.hvals(RESULTS_KEY)]
    pending = client.llen(TASKS_KEY) + client.llen(PROCESSING_KEY)
    dead = client.llen(DEAD_KEY)
    print(f"results={len(records)} expected={expect} still_queued={pending} dead={dead}")
    if len(records) < expect:
        print("INCOMPLETE: some tasks never produced a result", file=sys.stderr)

    _print_summary(records)
    if out is not None and records:
        settings = get_settings()
        write_report(
            out,
            cases=build_cases_from_records(records),
            model=settings.model_name,
            dataset=_REPO_ROOT.joinpath("eval", "datasets", "dev", "infra_understanding.yaml")
            .relative_to(_REPO_ROOT)
            .as_posix(),
            detail=f"队列模式 · {len(records)} 次调用",
            refresh_seconds=refresh,
        )
        print(f"page:   {out}")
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
    passed = sum(1 for record in records if record["passed"])
    stats = summary(latencies)
    print(
        f"overall {passed}/{len(records)} = {passed / len(records):.1%}"
        if records
        else "no results"
    )
    print(
        f"n={stats['n']} p50={format_ms(stats['p50'])} "
        f"p95={format_ms(stats['p95'])} p99={format_ms(stats['p99'])}"
    )
    for scenario, items in sorted(by_scenario.items()):
        ok = sum(1 for item in items if item["passed"])
        case_latencies = [
            item["usage"]["latencyMs"]
            for item in items
            if item.get("usage") and item["usage"].get("latencyMs") is not None
        ]
        case_stats = summary(case_latencies)
        print(
            f"  {scenario:36} {ok}/{len(items)} "
            f"n={case_stats['n']} p95={format_ms(case_stats['p95'])}"
        )


def _reclaim(client: Any, after_seconds: int) -> tuple[int, int]:
    """Return ``(reclaimed, killed)`` for in-flight tasks idle longer than ``after_seconds``."""
    script = client.register_script(_RECLAIM_LUA)
    moved, killed = script(
        keys=[PROCESSING_KEY, STARTED_KEY, TASKS_KEY, REJECTS_KEY, DEAD_KEY],
        args=[int(time.time()), after_seconds, MAX_REJECTS],
    )
    return int(moved), int(killed)


def show_dead() -> int:
    """Print the dead letters and how many reclaims each one survived before it was killed.

    A dead list nobody reads is a quieter version of losing the task, so this is a first-class
    command with an exit code: an empty list exits 0, a non-empty one exits 1 and can gate a run.
    """
    client = redis_client()
    payloads = client.lrange(DEAD_KEY, 0, -1)
    print(f"dead letters: {len(payloads)}")
    for payload in payloads:
        try:
            task = Task.from_payload(payload)
            label = f"{task.task_id} (scenario={task.scenario_id})"
        except (json.JSONDecodeError, KeyError, TypeError):
            label = f"<unreadable> {payload[:120]}"
        print(f"  - {label}")
    return 0 if not payloads else 1


def reclaim(after_seconds: int) -> int:
    """Command-line form: report what was recovered.

    ``after_seconds=0`` means "everything currently in flight", which is what the old manual
    ``requeue`` did - safe after a batch, wrong during one: it would yank tasks that are merely slow
    and they would run twice.
    """
    client = redis_client()
    moved, killed = _reclaim(client, after_seconds)
    print(f"reclaimed {moved} task(s) idle for more than {after_seconds}s")
    if killed:
        print(f"dead lettered {killed} task(s) after {MAX_REJECTS} reclaims")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    enqueue_parser = sub.add_parser("enqueue", help="push every case x repeat into the queue")
    enqueue_parser.add_argument(
        "--dataset",
        action="append",
        default=[],
        help="dataset file; repeat the flag to enqueue several datasets as one batch",
    )
    enqueue_parser.add_argument("--repeat", type=int, default=3)

    worker_parser = sub.add_parser("worker", help="consume tasks until the queue is empty")
    worker_parser.add_argument(
        "--limit", type=int, default=0, help="stop after N tasks (0 = no limit)"
    )

    collect_parser = sub.add_parser("collect", help="wait for results and print a summary")
    collect_parser.add_argument("--expect", type=int, required=True)
    collect_parser.add_argument(
        "--reclaim-after",
        type=int,
        default=0,
        help="seconds before an in-flight task counts as abandoned (0 = never reclaim)",
    )

    reclaim_parser = sub.add_parser("reclaim", help="move abandoned tasks back to the queue")
    reclaim_parser.add_argument(
        "--after",
        type=int,
        default=0,
        help="only reclaim tasks idle longer than this (0 = everything in flight)",
    )

    sub.add_parser("dead", help="list tasks that will not be retried again")

    collect_parser.add_argument(
        "--out",
        default=str(_REPO_ROOT / "eval" / "reports" / "queue-latest.html"),
        help="write the HTML page here ('' disables it)",
    )
    collect_parser.add_argument(
        "--refresh",
        type=int,
        default=0,
        help="auto-reload the page every N seconds (0 = off)",
    )

    args = parser.parse_args(argv)
    if args.command == "enqueue":
        paths = [Path(item) for item in args.dataset] or [DEFAULT_DATASET]
        enqueue(paths, args.repeat)
        return 0
    if args.command == "worker":
        run_worker(args.limit)
        return 0
    if args.command == "reclaim":
        return reclaim(args.after)
    if args.command == "dead":
        return show_dead()
    return collect(
        args.expect,
        reclaim_after=args.reclaim_after,
        out=Path(args.out) if args.out else None,
        refresh=args.refresh,
    )


if __name__ == "__main__":
    raise SystemExit(main())
