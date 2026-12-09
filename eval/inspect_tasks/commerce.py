"""The task-level eval as an Inspect ``Task``: same cases, same grading, Inspect's logs.

What this is, and is not
------------------------
This is a *thin* adapter. The solver calls the existing runner for one whole attempt (reset the
world -> drive the Agent over HTTP -> grade the authority rows) and the scorer only translates the
verdict. Nothing here decides whether a refund happened; ``eval/scorers/business_state.py`` and the
mechanism assertions in ``eval/runner.py`` still do, so the two entries cannot disagree on a case.

``contracts/eval-adapter.md`` describes a finer split (``FixtureEnv`` / ``AgentUnderTest`` /
``BusinessStateScorer`` as three separable pieces). This adapter does not make that split: the
runner's per-turn assertions read the database *between* turns, so driving and grading are
interleaved there, and pulling them apart is a refactor of the runner, not of this file.

Where the numbers come from
---------------------------
Inspect counts its optional grader calls separately; the Agent
under test calls its own model behind an HTTP API. Token figures are read from the Agent's metering
(``agent.v_run_cost``) and reported as a second score, so Inspect aggregates and displays them but
is not their source.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

_EVAL_DIR = Path(__file__).resolve().parent.parent
if str(_EVAL_DIR) not in sys.path:
    sys.path.insert(0, str(_EVAL_DIR))

import anyio  # noqa: E402
from inspect_ai import Task  # noqa: E402
from inspect_ai.dataset import MemoryDataset, Sample  # noqa: E402
from inspect_ai.log import transcript  # noqa: E402
from inspect_ai.model import ChatMessageAssistant, Model, ModelOutput  # noqa: E402
from inspect_ai.scorer import (  # noqa: E402
    Score,
    Scorer,
    Target,
    accuracy,
    mean,
    scorer,
    stderr,
)
from inspect_ai.solver import Generate, Solver, TaskState, solver  # noqa: E402

from inspect_tasks.details import DETAILS_KEY, SOURCE_PREFIX, detail_sections  # noqa: E402
from inspect_tasks.mapping import (  # noqa: E402
    InfrastructureFailure,
    sample_fields,
    score_value,
    total_tokens,
)

__all__ = ["AGENT_UNDER_TEST", "OUTCOME_KEY", "build_task"]

#: The name the log shows as the "model". It is the system under test, not a model Inspect called.
AGENT_UNDER_TEST = "commerce-agent"
#: Per-sample store key under which the solver leaves the attempt for the scorers.
OUTCOME_KEY = "commerce_outcome"


class _Outcome(Protocol):
    kind: str
    detail: str
    run_ids: tuple[str, ...]
    status: str | None
    reply: str | None


type AttemptFn = Callable[[dict[str, Any], str], _Outcome]
type UsageFn = Callable[[tuple[str, ...]], dict[str, int] | None]
type DetailsFn = Callable[[dict[str, Any], tuple[str, ...]], dict[str, Any]]


def build_task(
    cases: list[dict[str, Any]],
    *,
    attempt: AttemptFn,
    usage_of: UsageFn,
    order_id: str = "order-001",
    name: str = "commerce_after_sales",
    judge_model: str | Model | None = None,
    details_of: DetailsFn | None = None,
) -> Task:
    """Assemble the Task. ``attempt`` and ``usage_of`` are passed in so tests can run it offline."""

    @solver
    def drive_commerce_agent() -> Solver:
        async def solve(state: TaskState, generate: Generate) -> TaskState:
            case = state.metadata["case"]
            # The runner is synchronous (httpx.Client, psycopg); keep it off the event loop.
            outcome = await anyio.to_thread.run_sync(attempt, case, order_id)
            details: dict[str, Any] = {"runs": [], "errors": ["Details collector not configured"]}
            if details_of is not None:
                try:
                    details = await anyio.to_thread.run_sync(details_of, case, outcome.run_ids)
                except Exception as exc:
                    details = {"runs": [], "errors": [type(exc).__name__]}
            usage = (
                await anyio.to_thread.run_sync(usage_of, outcome.run_ids)
                if outcome.kind != "infrastructure"
                else None
            )
            state.store.set(
                OUTCOME_KEY,
                {
                    "kind": outcome.kind,
                    "detail": outcome.detail,
                    "status": outcome.status,
                    "reply": outcome.reply,
                    "run_ids": list(outcome.run_ids),
                    "usage": usage,
                    "judge_facts": getattr(outcome, "judge_facts", None),
                },
            )
            state.metadata[DETAILS_KEY] = details
            # Calibration needs the same evidence the judge saw, but not the judge's verdict: a
            # human labelling the reply must not be anchored by the grade they are supposed to check.
            state.metadata["commerce_agent_observation"] = {
                "reply": outcome.reply,
                "status": outcome.status,
                "judge_facts": getattr(outcome, "judge_facts", None),
            }
            for title, content in detail_sections(case, state.store.get(OUTCOME_KEY), details):
                transcript().info(content, source=SOURCE_PREFIX + title)
            state.output = ModelOutput.from_content(
                model=AGENT_UNDER_TEST, content=outcome.reply or ""
            )
            if outcome.reply:
                state.messages.append(ChatMessageAssistant(content=outcome.reply))
            if outcome.kind == "infrastructure":
                raise InfrastructureFailure(outcome.detail)
            return state

        return solve

    @scorer(metrics=[accuracy(), stderr()])
    def business_state() -> Scorer:
        async def score(state: TaskState, target: Target) -> Score:
            seen = state.store.get(OUTCOME_KEY)
            return Score(
                value=score_value(seen["kind"]),
                answer=seen["status"],
                explanation=seen["detail"],
                metadata={"run_ids": seen["run_ids"], "usage": seen["usage"]},
            )

        return score

    @scorer(metrics=[mean()])
    def run_tokens() -> Scorer:
        async def score(state: TaskState, target: Target) -> Score | None:
            usage = state.store.get(OUTCOME_KEY)["usage"]
            total = total_tokens(usage)
            # No run was created, so there is no cost to average in -- not a cost of zero.
            if total is None:
                return None
            return Score(value=total, metadata=usage)

        return score

    samples = []
    for case in cases:
        fields = sample_fields(case)
        samples.append(
            Sample(
                id=fields.id,
                input=fields.input,
                target=fields.target,
                metadata=fields.metadata,
            )
        )
    scorers = [business_state(), run_tokens()]
    if judge_model is not None:
        from inspect_tasks.judge import reply_review

        scorers.append(reply_review(judge_model))
    return Task(
        name=name,
        dataset=MemoryDataset(samples),
        solver=drive_commerce_agent(),
        scorer=scorers,
    )
