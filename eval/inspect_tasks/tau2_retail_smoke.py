"""Five original Tau2 retail tasks; bounded environment smoke, not CommerceAgent accuracy."""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "agent-service"))


def main() -> int:
    from app.config.settings import get_settings
    from inspect_ai import eval as inspect_eval
    from inspect_ai.model import GenerateConfig, get_model
    from inspect_evals.tau2 import tau2_retail

    settings = get_settings()
    if not settings.is_model_api_key_configured:
        raise SystemExit("MODEL_API_KEY is missing")
    os.environ.update(
        GIT_CONFIG_COUNT="1",
        GIT_CONFIG_KEY_0="core.quotePath",
        GIT_CONFIG_VALUE_0="true",
    )
    config = GenerateConfig(max_retries=0, timeout=60, max_tokens=2048)
    # The configured endpoint is OpenAI-compatible; preserve the system role.
    model = get_model(
        f"openai-api/commerce/{settings.model_name}",
        base_url=settings.model_base_url,
        api_key=settings.model_api_key.get_secret_value(),
        responses_api=False,
        strict_tools=False,
        config=config,
    )
    task = tau2_retail(shuffle=False, message_limit=30)
    selected = [str(sample.id) for sample in list(task.dataset)[:5]]
    if len(selected) != 5:
        raise SystemExit("Expected at least five retail samples")
    # Task.name is read-only; keep the upstream tau2_retail name.
    task.metadata = {
        **(task.metadata or {}),
        "scope": "original benchmark agent and environment; not CommerceAgent",
        "smoke_only": True,
        "selected_ids": selected,
        "simulator_model": str(model),
        "conversation_limit": 30,
    }
    print(f"REAL model calls: retail IDs {selected}; model={settings.model_name}", flush=True)
    print(
        "Agent + simulated user share the model. No CommerceAgent business DB writes.", flush=True
    )
    print("Bounded smoke: 30 dialogue iterations, 200000 cumulative tokens and 300s per sample.", flush=True)
    (log,) = inspect_eval(
        task,
        model=model,
        model_roles={"user": model},
        sample_id=selected,
        epochs=1,
        max_samples=1,
        max_connections=1,
        fail_on_error=False,
        token_limit=200000,
        time_limit=300,
        log_dir=str(ROOT / "eval" / "reports" / "inspect"),
        display="plain",
    )
    print(f"Inspect log: {log.location}")
    failed = log.status != "success" or len(log.samples or []) != len(selected)
    for sample in log.samples or []:
        # Tau2 catches generation exceptions internally, so sample.error alone
        # can miss HTTP failures and misleadingly report a normal incorrect score.
        model_errors = [
            event.error
            for event in sample.events
            if event.event == "model" and getattr(event, "error", None)
        ]
        limits = [event for event in sample.events if event.event == "sample_limit"]
        failed = failed or bool(sample.error) or bool(model_errors) or bool(limits)
        scores = {name: score.value for name, score in (sample.scores or {}).items()}
        print(
            f"sample={sample.id} scores={scores} error={bool(sample.error)} "
            f"model_errors={len(model_errors)} truncated={bool(limits)}"
        )
        if limits:
            print(f"  Incomplete due to limit: {limits[0].message}")
        if model_errors:
            print(f"  Model request failed: {model_errors[0]}")
    if failed:
        print("Environment smoke failed; do not interpret these results as model accuracy.")
    print("Limits may prevent completion. This is an environment smoke, not a benchmark score.")
    return 2 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
