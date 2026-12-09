"""Agent details are read-only, visible in Inspect, and never change grading."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
pytest.importorskip("inspect_ai")

from inspect_ai import eval as inspect_eval  # noqa: E402
from inspect_ai.event import InfoEvent  # noqa: E402
from inspect_ai.log import read_eval_log  # noqa: E402
from inspect_tasks import details, enrich_log  # noqa: E402
from inspect_tasks.commerce import build_task  # noqa: E402


def snapshot() -> dict[str, Any]:
    return {
        "observed_at": "2026-12-03T08:00:00+00:00",
        "runs": [
            {
                "run_id": "run-1",
                "view": {
                    "runId": "run-1",
                    "intent": "UNKNOWN",
                    "clarification": {"kind": "INTENT_UNKNOWN"},
                },
                "events": [
                    {
                        "eventType": "STATE_TRANSITION",
                        "node": "waiting_user",
                        "status": "WAITING_USER",
                    }
                ],
                "errors": [],
            }
        ],
        "errors": [],
    }


def test_collector_only_gets_owned_runs_and_drops_unrelated_fields(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import runner

    monkeypatch.setattr(runner, "mint_token", lambda user: "fixture-secret")
    monkeypatch.setattr(runner, "AGENT_BASE", "https://fixture.invalid/api/v1/agent")
    requests: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        assert request.method == "GET"
        assert request.headers["Authorization"] == "Bearer fixture-secret"
        if request.url.path.endswith("/trace"):
            return httpx.Response(
                200, json=[{"node": "waiting_user", "secret": "must-not-persist"}]
            )
        return httpx.Response(
            200,
            json={
                "runId": "run-1",
                "intent": "UNKNOWN",
                "secret": "must-not-persist",
                "clarification": {"kind": "INTENT_UNKNOWN", "secret": "must-not-persist"},
            },
        )

    client_class = httpx.Client
    monkeypatch.setattr(
        details.httpx,
        "Client",
        lambda **kwargs: client_class(transport=httpx.MockTransport(respond)),
    )
    result = details.collect_details({"user": "customer-001"}, ("run-1", "run-1"))
    assert len(requests) == 2
    assert result["runs"][0]["view"]["intent"] == "UNKNOWN"
    assert "fixture-secret" not in json.dumps(result)
    assert "must-not-persist" not in json.dumps(result)


@pytest.mark.parametrize("failure", ["http", "exception"])
def test_collector_keeps_partial_evidence_without_error_bodies(
    monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    import runner

    monkeypatch.setattr(runner, "mint_token", lambda user: "fixture-secret")

    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/trace"):
            return httpx.Response(200, json=[{"node": "understand"}])
        if failure == "exception":
            raise httpx.ReadTimeout("private-provider-detail", request=request)
        return httpx.Response(404, text="private-provider-detail")

    client_class = httpx.Client
    monkeypatch.setattr(
        details.httpx,
        "Client",
        lambda **kwargs: client_class(transport=httpx.MockTransport(respond)),
    )
    result = details.collect_details({"user": "customer-001"}, ("run-1",))
    assert result["runs"][0]["view"] is None
    assert result["runs"][0]["events"] == [{"node": "understand"}]
    assert result["runs"][0]["errors"]
    assert "private-provider-detail" not in json.dumps(result)


def run_fixture(tmp_path: Path, collector: Any) -> Any:
    outcome = SimpleNamespace(
        kind="fail",
        detail="expected COMPLETED, got WAITING_USER",
        run_ids=("run-1",),
        status="WAITING_USER",
        reply="等待用户补充信息后继续。",
        judge_facts=None,
    )
    task = build_task(
        [
            {
                "caseId": "return",
                "request": "收到货了，不想要了",
                "user": "customer-001",
                "expect": {"terminalStatus": "COMPLETED"},
            }
        ],
        attempt=lambda case, order: outcome,
        usage_of=lambda ids: {"input_tokens": 900, "output_tokens": 112},
        details_of=collector,
    )
    (log,) = inspect_eval(task, model=None, display="none", log_dir=str(tmp_path))
    return log


def test_details_are_in_transcript_and_messages_without_changing_grade(tmp_path: Path) -> None:
    log = run_fixture(tmp_path, lambda case, ids: snapshot())
    # Large InfoEvent bodies are stored as attachments; read them back the way a viewer does.
    saved = read_eval_log(str(log.location), resolve_attachments=True)
    sample = saved.samples[0]
    assert sample.error is None
    assert sample.scores["business_state"].value == "I"
    assert sample.scores["run_tokens"].value == 1012
    events = [e for e in sample.events if isinstance(e, InfoEvent)]
    assert len(events) == 4
    assert "INTENT_UNKNOWN" in str(events[2].data)
    assert "waiting_user" in str(events[3].data)
    assert sample.messages[-1].content == "等待用户补充信息后继续。"
    assert not saved.stats.model_usage


def test_details_failure_does_not_erase_business_failure(tmp_path: Path) -> None:
    def unavailable(case: Any, ids: Any) -> Any:
        raise RuntimeError("private-provider-detail")

    log = run_fixture(tmp_path, unavailable)
    sample = log.samples[0]
    assert sample.error is None
    assert sample.scores["business_state"].value == "I"
    assert sample.metadata[details.DETAILS_KEY]["errors"] == ["RuntimeError"]
    assert "private-provider-detail" not in str(sample.events)


def test_enrichment_preserves_original_scores_usage_and_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    log = run_fixture(tmp_path, lambda case, ids: snapshot())
    source = Path(log.location)
    original_bytes = source.read_bytes()
    monkeypatch.setattr(enrich_log, "collect_details", lambda case, ids: snapshot())
    assert enrich_log.main([str(source)]) == 0
    output = source.with_name(source.stem + "-agent-details.eval")
    enriched = read_eval_log(str(output), resolve_attachments=True)
    original = read_eval_log(str(source), resolve_attachments=True)
    assert source.read_bytes() == original_bytes
    assert enriched.samples[0].scores == original.samples[0].scores
    assert enriched.samples[0].output == original.samples[0].output
    assert enriched.stats.model_usage == original.stats.model_usage
    events = [e for e in enriched.samples[0].events if isinstance(e, InfoEvent)]
    assert len(events) == 4
    assert all(e.metadata["read_only_enrichment"] for e in events)
    with pytest.raises(SystemExit, match="already exists"):
        enrich_log.main([str(source)])
