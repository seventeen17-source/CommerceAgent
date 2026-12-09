"""Run a task-level dataset through Inspect AI.

Usage (from the repository root, with the ``eval`` dependency group installed)::

    python eval/inspect_tasks/run.py --dataset eval/datasets/dev/task_level.yaml --case <scenarioId>

It needs exactly what ``eval/runner.py`` needs (PostgreSQL + Java with the eval profile + the Agent)
and **calls the real model through the Agent**, so it is run only when asked for.

Why a script and not ``inspect eval``: the fixture world is shared, so a batch has to hold the world
lock for its whole duration and run one sample at a time. Both are set here and cannot be forgotten
on a command line.

Two outputs: Inspect's own log (open it with ``inspect view --log-dir <dir>``) and, with ``--out``,
the same JSON report ``runner.py --out`` writes, so ``eval/tools/gate.py`` compares either entry.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

_EVAL_DIR = Path(__file__).resolve().parent.parent
if str(_EVAL_DIR) not in sys.path:
    sys.path.insert(0, str(_EVAL_DIR))

from task_report import Attempt, build_report  # noqa: E402

from inspect_tasks.mapping import attempt_kind  # noqa: E402

__all__ = ["GIT_ENV", "SCORER", "attempts_from_log", "main"]

#: Inspect records the git revision by running ``git status --porcelain`` and decoding the output
#: with the console code page. With ``core.quotePath=false`` (set on this machine) git prints
#: non-ASCII file names raw, as UTF-8; on a GBK console the decode fails and inspect-ai 0.3.294
#: crashes before the first sample (``'NoneType' object has no attribute 'strip'``). Forcing quoted
#: paths, for the git processes this script starts only, keeps that output ASCII.
GIT_ENV = {
    "GIT_CONFIG_COUNT": "1",
    "GIT_CONFIG_KEY_0": "core.quotePath",
    "GIT_CONFIG_VALUE_0": "true",
}

#: The scorer whose value decides pass / fail. ``run_tokens`` is reported, never graded on.
SCORER = "business_state"

#: Written next to ``--out`` when the auxiliary reply review is enabled. A separate file on purpose:
#: the gate reads ``--out``, so the grader must not be able to move a business number through it.
REPLY_REVIEW_SUFFIX = ".reply-review.json"


def reply_review_rows(log: Any) -> list[dict[str, Any]]:
    """Every sample's auxiliary grade, including attempts that never reached the grader.

    ``grade`` is ``None`` for a sample without a ``reply_review`` score -- an infrastructure error
    ends the attempt before scoring. These rows are annotation; ``business_state`` remains the only
    verdict, and ``eval/tools/benchmark_score.py`` never reads this file.
    """
    rows: list[dict[str, Any]] = []
    for sample in log.samples or []:
        review = (sample.scores or {}).get("reply_review")
        if review is None:
            rows.append(
                {
                    "case": str(sample.id),
                    "epoch": int(sample.epoch),
                    "grade": None,
                    "valid": False,
                    "explanation": "not scored: the attempt ended before the reply review",
                }
            )
            continue
        rows.append(
            {
                "case": str(sample.id),
                "epoch": int(sample.epoch),
                "grade": str(review.value),
                "valid": bool((review.metadata or {}).get("grade_valid", False)),
                "explanation": review.explanation or "",
            }
        )
    return rows


def reply_review_path(out: Path) -> Path:
    """``eval/reports/run-1/novel-branch.json`` -> ``.../novel-branch.reply-review.json``."""
    return out.with_name(out.stem + REPLY_REVIEW_SUFFIX)


def attempts_from_log(log: Any) -> list[Attempt]:
    """Every (sample, epoch) of one Inspect log as a runner ``Attempt``."""
    attempts: list[Attempt] = []
    for sample in log.samples or []:
        score = (sample.scores or {}).get(SCORER)
        errored = sample.error is not None
        kind = attempt_kind(errored=errored, value=None if score is None else score.value)
        if errored:
            detail = sample.error.message
        elif score is None:
            detail = "the sample finished without a business_state score"
        else:
            detail = score.explanation or ""
        attempts.append(Attempt(str(sample.id), int(sample.epoch), kind, detail))
    return attempts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run a task-level dataset through Inspect AI.")
    parser.add_argument("--dataset", required=True, type=Path)
    parser.add_argument(
        "--case", action="append", default=[], help="run this scenarioId; repeat for a small batch"
    )
    parser.add_argument("--order-id", default="order-001")
    parser.add_argument("--repeat", type=int, default=1, help="Inspect epochs per case")
    parser.add_argument("--log-dir", type=Path, default=_EVAL_DIR / "reports" / "inspect")
    parser.add_argument("--out", type=Path, default=None, help="also write a gate.py report")
    parser.add_argument("--judge-model", help="opt-in Inspect model id for auxiliary reply review")
    parser.add_argument("--judge-base-url", help="optional compatible endpoint for the grader")
    parser.add_argument(
        "--judge-from-agent-config",
        action="store_true",
        help="opt in to reply review using MODEL_* from agent-service/.env",
    )
    args = parser.parse_args(argv)
    if args.judge_from_agent_config and (args.judge_model or args.judge_base_url):
        parser.error("--judge-from-agent-config cannot be combined with --judge-model/base-url")
    if args.judge_base_url and not args.judge_model:
        parser.error("--judge-base-url requires --judge-model")
    if args.repeat < 1:
        parser.error("--repeat must be at least 1")

    os.environ.update(GIT_ENV)

    import runner
    from inspect_ai import eval as inspect_eval
    from world_lock import EvalWorldBusy, EvalWorldUnavailable, hold_eval_world

    from inspect_tasks.commerce import build_task
    from inspect_tasks.details import collect_details

    cases = runner.load_cases(args.dataset)
    if args.case:
        requested = set(args.case)
        available = {c.get("scenarioId") for c in cases}
        missing = requested - available
        if missing:
            raise SystemExit(f"unknown scenarioId(s): {', '.join(sorted(missing))}")
        cases = [c for c in cases if c.get("scenarioId") in requested]
    if not cases:
        raise SystemExit("dataset contains no cases")

    judge_model = None
    if args.judge_model or args.judge_from_agent_config:
        from inspect_ai.model import GenerateConfig, get_model

        model_id = args.judge_model
        base_url = args.judge_base_url
        api_key = os.environ.get("INSPECT_JUDGE_API_KEY")
        model_args: dict[str, Any] = {}
        if args.judge_from_agent_config:
            from app.config.settings import get_settings

            settings = get_settings()
            if not settings.is_model_api_key_configured:
                raise SystemExit("MODEL_API_KEY is missing; configure agent-service/.env")
            model_id = f"openai/{settings.model_name}"
            base_url = settings.model_base_url
            api_key = settings.model_api_key.get_secret_value()
            model_args["responses_api"] = False
        judge_model = get_model(
            model_id,
            base_url=base_url,
            api_key=api_key,
            # 2048 was not enough for a reasoning model: graders spent the whole budget thinking and
            # returned an empty completion (stop_reason=max_tokens), recorded as "no valid verdict".
            # Raise the ceiling and turn thinking off for the grader: this is a judging call with a
            # short rubric, not a reasoning task, and an unfinished answer is still reported as
            # unscored rather than guessed.
            config=GenerateConfig(
                max_retries=0,
                timeout=120,
                max_tokens=16384,
                extra_body={"enable_thinking": False},
            ),
            **model_args,
        )
    print(
        f"REAL Agent eval: {len(cases)} cases x {args.repeat}; "
        f"reply review {'enabled' if judge_model is not None else 'disabled'}. "
        "Each case resets the shared eval fixtures; do not reset them manually during this batch.",
        flush=True,
    )
    task = build_task(
        cases,
        attempt=runner._attempt,
        usage_of=runner.run_token_totals,
        order_id=args.order_id,
        judge_model=judge_model,
        details_of=collect_details,
    )
    try:
        with hold_eval_world(runner.COMMERCE_DSN):
            (log,) = inspect_eval(
                task,
                model=None,
                epochs=args.repeat,
                # One shared fixture world: samples must not overlap (see eval/world_lock.py).
                max_samples=1,
                # An infrastructure error ends that sample, not the batch.
                fail_on_error=False,
                log_dir=str(args.log_dir),
                display="plain",
            )
    except (EvalWorldBusy, EvalWorldUnavailable) as exc:
        print(f"[infrastructure] {exc}")
        return 2

    attempts = attempts_from_log(log)
    for attempt in attempts:
        print(f"[{attempt.kind:>14}] {attempt.number} {attempt.scenario_id}: {attempt.detail}")
    if judge_model is not None:
        rows = reply_review_rows(log)
        for row in rows:
            if row["grade"] is None:
                label = "not scored"
            elif row["valid"]:
                label = str(row["grade"])
            else:
                label = f"{row['grade']} (no valid model verdict)"
            reason = (
                row["explanation"].strip().splitlines()[0] if row["explanation"].strip() else ""
            )
            print(f"[reply_review] {row['case']}: {label}; {reason}")
        if args.out is not None:
            sidecar = reply_review_path(args.out)
            sidecar.parent.mkdir(parents=True, exist_ok=True)
            sidecar.write_text(
                json.dumps(
                    {
                        "auxiliaryOnly": True,
                        "calibrated": False,
                        "dataset": str(args.dataset),
                        "repeat": args.repeat,
                        "rows": rows,
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            print(f"reply review: {sidecar}")
    report = build_report(attempts, dataset=str(args.dataset), repeat=args.repeat)
    print(json.dumps(report["summary"]))
    print(f"inspect log: {log.location}")
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"report: {args.out}")
    return 2 if any(a.kind == "infrastructure" for a in attempts) else 0


if __name__ == "__main__":
    raise SystemExit(main())
