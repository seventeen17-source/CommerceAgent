"""The Inspect entry reports the same verdicts as the runner. No model, no services.

The attempt function is a stand-in, so what is exercised is the adapter itself -- through a real
``inspect_ai.eval`` call -- and nothing the stand-in says is evidence about the Agent.
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from inspect_tasks.mapping import (
    FAIL,
    PASS,
    InfrastructureFailure,
    attempt_kind,
    sample_fields,
    score_value,
    total_tokens,
)
from task_report import build_report

# --- vocabulary: needs neither the harness nor the services ---------------------------------


def test_a_single_turn_case_becomes_a_sample_that_carries_the_whole_case() -> None:
    case = {
        "caseId": "us1-delayed",
        "scenarioId": "refund-delayed",
        "request": "order-001 has not arrived, refund it",
        "expect": {"terminalStatus": "COMPLETED"},
    }
    fields = sample_fields(case)
    assert (fields.id, fields.input, fields.target) == (
        "refund-delayed",
        "order-001 has not arrived, refund it",
        "COMPLETED",
    )
    assert fields.metadata == {"case": case}


def test_a_multi_turn_case_shows_its_first_turn_and_its_last_expected_status() -> None:
    case = {
        "caseId": "lc",
        "request": "ignored when turns are present",
        "turns": [
            {"request": "first", "expect": {"status": "WAITING_USER"}},
            {"request": "last", "expect": {"status": "COMPLETED"}},
        ],
    }
    fields = sample_fields(case)
    assert (fields.id, fields.input, fields.target) == ("lc", "first", "COMPLETED")


def test_infrastructure_can_never_be_turned_into_a_score() -> None:
    assert (score_value("pass"), score_value("fail")) == (PASS, FAIL)
    with pytest.raises(InfrastructureFailure):
        score_value("infrastructure")


def test_a_sample_without_a_usable_score_is_infrastructure_not_a_failure() -> None:
    assert attempt_kind(errored=False, value=PASS) == "pass"
    assert attempt_kind(errored=False, value=FAIL) == "fail"
    assert attempt_kind(errored=True, value=PASS) == "infrastructure"
    assert attempt_kind(errored=False, value=None) == "infrastructure"


def test_no_run_means_no_token_figure_rather_than_zero() -> None:
    assert total_tokens(None) is None
    assert total_tokens({"input_tokens": 900, "output_tokens": 100, "llm_calls": 3}) == 1000


def test_the_runner_reports_each_run_once_in_the_order_it_was_created() -> None:
    pytest.importorskip("httpx")
    import runner

    seen = runner._observed(
        [
            {"runId": "r1", "status": "WAITING_USER"},
            {"runId": "r1", "status": "COMPLETED", "finalMessage": "done"},
        ]
    )
    assert seen == {"run_ids": ("r1",), "status": "COMPLETED", "reply": "done"}
    assert runner._observed([]) == {}
    assert runner.run_token_totals(()) is None


# --- through a real Inspect run, with a stand-in for the Agent ------------------------------


def _outcome(kind: str, detail: str, run_ids: tuple[str, ...] = ("run-1",)) -> Any:
    return SimpleNamespace(
        kind=kind, detail=detail, run_ids=run_ids, status="COMPLETED", reply="ok"
    )


def _run(
    tmp_path: Path, cases: list[dict[str, Any]], attempt: Any, *, epochs: int = 1
) -> Any:
    pytest.importorskip("inspect_ai")
    from inspect_ai import eval as inspect_eval
    from inspect_tasks.commerce import build_task

    task = build_task(
        cases,
        attempt=attempt,
        usage_of=lambda run_ids: (
            {"input_tokens": 900, "output_tokens": 100} if run_ids else None
        ),
    )
    (log,) = inspect_eval(
        task,
        model=None,
        epochs=epochs,
        max_samples=1,
        fail_on_error=False,
        log_dir=str(tmp_path),
        display="none",
    )
    return log


def _cases(*ids: str) -> list[dict[str, Any]]:
    return [{"caseId": each, "request": f"request for {each}"} for each in ids]


def test_the_constants_are_inspects_own() -> None:
    scorer = pytest.importorskip("inspect_ai.scorer")
    assert (PASS, FAIL) == (scorer.CORRECT, scorer.INCORRECT)


def test_pass_fail_and_infrastructure_come_back_as_the_runner_would_report_them(
    tmp_path: Path,
) -> None:
    from inspect_tasks.run import attempts_from_log

    verdicts = {
        "a": _outcome("pass", "business state matches the case"),
        "b": _outcome("fail", "expected status COMPLETED, got SAFE_STOP"),
        "c": _outcome("infrastructure", "reset endpoint is not registered", ()),
    }
    log = _run(tmp_path, _cases("a", "b", "c"), lambda case, _: verdicts[case["caseId"]])

    attempts = attempts_from_log(log)
    assert [(a.scenario_id, a.number, a.kind) for a in attempts] == [
        ("a", 1, "pass"),
        ("b", 1, "fail"),
        ("c", 1, "infrastructure"),
    ]
    assert attempts[1].detail == "expected status COMPLETED, got SAFE_STOP"
    assert "reset endpoint is not registered" in attempts[2].detail

    report = build_report(attempts, dataset="d.yaml", repeat=1)
    by_id = {case["scenarioId"]: case for case in report["cases"]}
    assert (by_id["c"]["total"], by_id["c"]["infrastructure"]) == (0, 1)

    # Inspect's own metric agrees: the errored sample is not in the denominator.
    graded = {score.name: score for score in log.results.scores}
    assert graded["business_state"].metrics["accuracy"].value == 0.5


def test_each_epoch_is_one_attempt_so_a_flaky_case_shows_as_flaky(tmp_path: Path) -> None:
    from inspect_tasks.run import attempts_from_log

    calls: list[str] = []

    def attempt(case: dict[str, Any], _: str) -> Any:
        calls.append(case["caseId"])
        return _outcome("pass" if len(calls) == 1 else "fail", f"attempt {len(calls)}")

    log = _run(tmp_path, _cases("a"), attempt, epochs=2)
    attempts = attempts_from_log(log)
    assert sorted((a.number, a.kind) for a in attempts) == [(1, "pass"), (2, "fail")]
    (case,) = build_report(attempts, dataset="d.yaml", repeat=2)["cases"]
    assert case["stability"] == "flaky"


def test_the_entry_survives_inspects_own_git_lookup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Inspect skips its git lookup under pytest, which is how a crash there once went unseen.

    On a checkout with non-ASCII untracked file names and a non-UTF-8 console the lookup crashed
    before the first sample. Here the skip is switched off and the entry's guard is applied, so the
    lookup really runs. On a machine without those conditions this passes either way.
    """
    from inspect_tasks.run import GIT_ENV

    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    for key, value in GIT_ENV.items():
        monkeypatch.setenv(key, value)
    log = _run(tmp_path, _cases("a"), lambda case, _: _outcome("pass", "ok"))
    assert log.status == "success"
    assert log.eval.model == "none/none"
    # Inspect made no model call of its own, so its usage is empty: tokens come from `run_tokens`.
    assert log.stats.model_usage == {}


def test_the_script_writes_a_report_the_gate_can_read_and_exits_2_on_infrastructure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    pytest.importorskip("inspect_ai")
    pytest.importorskip("httpx")
    import json
    from contextlib import contextmanager

    import runner
    import world_lock
    from inspect_tasks import run

    dataset = tmp_path / "d.yaml"
    dataset.write_text(
        "cases:\n"
        "  - {caseId: a, scenarioId: s-pass, request: one}\n"
        "  - {caseId: b, scenarioId: s-infra, request: two}\n",
        encoding="utf-8",
    )
    held: list[str] = []

    @contextmanager
    def fake_lock(dsn: str) -> Any:
        held.append("held")
        yield
        held.append("released")

    verdicts = {
        "a": _outcome("pass", "business state matches the case"),
        "b": _outcome("infrastructure", "reset refused with 409", ()),
    }
    monkeypatch.setattr(world_lock, "hold_eval_world", fake_lock)
    monkeypatch.setattr(runner, "_attempt", lambda case, _: verdicts[case["caseId"]])
    monkeypatch.setattr(runner, "run_token_totals", lambda run_ids: None)

    out = tmp_path / "report.json"
    code = run.main(
        ["--dataset", str(dataset), "--log-dir", str(tmp_path / "logs"), "--out", str(out)]
    )

    assert code == 2
    assert held == ["held", "released"]
    report = json.loads(out.read_text(encoding="utf-8"))
    by_id = {case["scenarioId"]: case for case in report["cases"]}
    assert (by_id["s-pass"]["passed"], by_id["s-pass"]["total"]) == (1, 1)
    assert (by_id["s-infra"]["total"], by_id["s-infra"]["infrastructure"]) == (0, 1)
    assert "inspect log:" in capsys.readouterr().out


def test_tokens_are_averaged_only_over_attempts_that_created_a_run(tmp_path: Path) -> None:
    verdicts = {
        "a": _outcome("pass", "ok"),
        "b": _outcome("fail", "run was not created: 400", ()),
    }
    log = _run(tmp_path, _cases("a", "b"), lambda case, _: verdicts[case["caseId"]])

    graded = {score.name: score for score in log.results.scores}
    assert graded["run_tokens"].metrics["mean"].value == 1000
    by_id = {sample.id: sample for sample in log.samples}
    assert by_id["a"].scores["business_state"].metadata == {
        "run_ids": ["run-1"],
        "usage": {"input_tokens": 900, "output_tokens": 100},
    }
    assert "run_tokens" not in by_id["b"].scores
    assert by_id["a"].output.completion == "ok"
