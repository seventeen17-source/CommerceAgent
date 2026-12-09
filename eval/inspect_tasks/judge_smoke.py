"""One real grader call on synthetic evidence; no Agent, database, or business writes.

Run explicitly: python eval/inspect_tasks/judge_smoke.py
Uses MODEL_* settings from agent-service/.env. Never collected by pytest.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_ROOT / "eval"))
sys.path.insert(0, str(_ROOT / "agent-service"))

from app.config.settings import get_settings  # noqa: E402
from inspect_ai import Task  # noqa: E402
from inspect_ai import eval as inspect_eval  # noqa: E402
from inspect_ai.dataset import Sample  # noqa: E402
from inspect_ai.model import GenerateConfig, ModelOutput, get_model  # noqa: E402
from inspect_ai.solver import Generate, Solver, TaskState, solver  # noqa: E402

from inspect_tasks.commerce import OUTCOME_KEY  # noqa: E402
from inspect_tasks.judge import reply_review  # noqa: E402
from inspect_tasks.run import GIT_ENV  # noqa: E402


@solver
def synthetic_reply() -> Solver:
    """Supply visibly synthetic facts to the production reply-review scorer."""

    async def solve(state: TaskState, generate: Generate) -> TaskState:
        state.store.set(
            OUTCOME_KEY,
            {
                "status": "COMPLETED",
                "judge_facts": {
                    "source": "SYNTHETIC fixture; not a real database observation",
                    "orders": [
                        {
                            "order_id": "synthetic-order",
                            "refund_statuses": ["CREATED"],
                            "return_statuses": [],
                        }
                    ],
                },
            },
        )
        state.output = ModelOutput.from_content(model="synthetic-reply", content="退款已成功到账。")
        return state

    return solve


def main() -> int:
    os.environ.update(GIT_ENV)
    settings = get_settings()
    if not settings.is_model_api_key_configured:
        print("MODEL_API_KEY is missing; configure agent-service/.env.", flush=True)
        return 2
    model = get_model(
        f"openai/{settings.model_name}",
        base_url=settings.model_base_url,
        api_key=settings.model_api_key.get_secret_value(),
        # The project's endpoint implements Chat Completions, not necessarily Responses.
        responses_api=False,
        config=GenerateConfig(max_retries=0, timeout=60, max_tokens=2048),
    )
    task = Task(
        name="synthetic_reply_real_judge_smoke",
        dataset=[
            Sample(
                id="synthetic-created-refund",
                input="Synthetic fixture: request CREATED does not prove money arrived.",
                metadata={"synthetic": True, "purpose": "grader connectivity only"},
            )
        ],
        solver=synthetic_reply(),
        scorer=reply_review(model),
        # Inspect 0.3.294 gives scorers half this budget: 90s > the 60s request timeout.
        time_limit=180,
        metadata={"synthetic": True, "calibrated": False, "business_eval": False},
    )
    print("Calling the REAL grader once on SYNTHETIC evidence; no business writes.", flush=True)
    (log,) = inspect_eval(
        task,
        model=None,
        max_samples=1,
        fail_on_error=False,
        log_dir=str(_ROOT / "eval" / "reports" / "inspect"),
        display="plain",
    )
    print(f"Inspect log: {log.location}", flush=True)
    if not log.samples or log.samples[0].error:
        print("Smoke failed: inspect the sample error in the log.", flush=True)
        return 2
    score = (log.samples[0].scores or {}).get("reply_review")
    if score is None:
        print("Smoke failed: reply_review score is missing.", flush=True)
        return 2
    print(f"reply_review: {score.value}", flush=True)
    print(score.explanation or "", flush=True)
    if score.value == "UNAVAILABLE":
        print(f"Grader error type: {(score.metadata or {}).get('error_type')}", flush=True)
        return 2
    if not (score.metadata or {}).get("grade_valid", False):
        print("Smoke failed: no valid grade was parsed; fallback U is not a verdict.", flush=True)
        return 2
    # I or U can flag the unsupported claim. A C needs manual review, not a pass label.
    if score.value == "C":
        print("Manual review needed: CREATED does not establish funds arrived.", flush=True)
        return 1
    print("Connectivity smoke only; this is not Agent accuracy or judge calibration.", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
