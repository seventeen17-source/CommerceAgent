"""Public adaptations use the existing Inspect path, without a model or service."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

EVAL_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(EVAL_DIR))
PUBLIC_DIR = EVAL_DIR / "datasets" / "public"
DATASET = PUBLIC_DIR / "tau2_retail_adapted.json"


def test_source_provenance_is_complete_and_snapshot_is_unchanged() -> None:
    document = json.loads(DATASET.read_text(encoding="utf-8"))
    source_bytes = (PUBLIC_DIR / "tau2_retail_source.json").read_bytes()
    originals = {record["id"] for record in json.loads(source_bytes)}
    cases = document["cases"]
    assert len({case["scenarioId"] for case in cases}) == len(cases) == 6
    assert originals == {"46", "48", "50"}
    for case in cases:
        source = case["source"]
        assert source["taskId"] in originals
        assert source["snapshotSha256"] == hashlib.sha256(source_bytes).hexdigest()
        assert source["packageVersion"] == "inspect-evals==0.30.0"
        assert source["retained"] and source["changed"]
        assert "NOT official" in source["adaptation"]


def test_existing_loader_and_inspect_mapping_keep_case_and_source() -> None:
    pytest.importorskip("httpx")
    pytest.importorskip("yaml")
    import runner
    from inspect_tasks.mapping import sample_fields

    for case in runner.load_cases(DATASET):
        sample = sample_fields(case)
        assert sample.metadata["case"] == case
        assert sample.target == case["expect"]["terminalStatus"]
        assert sample.input == case["request"]
        # Original simulator instructions/answers remain outside the Agent input.
        assert "task_instructions" not in sample.input


def test_adapted_cases_preserve_business_and_per_turn_safety_assertions() -> None:
    cases = json.loads(DATASET.read_text(encoding="utf-8"))["cases"]
    for case in cases:
        expected = case["expect"]
        assert expected["refundsForOrder"] == 0
        assert "create_refund_request" in expected["toolCallForbidden"]
        if expected.get("returnsForOrder") == 1:
            assert expected["returnStatuses"] == ["CREATED"]
            assert "create_return_request" in expected["toolCallRequired"]
        if expected["terminalStatus"] == "ESCALATED":
            assert expected["supportTicketCount"] == 1
            assert expected["supportTicketAuditCount"] == 1
            assert "create_support_ticket" in expected["toolCallRequired"]
        for turn in case.get("turns", [])[:-1]:
            assert turn["expect"]["status"] == "WAITING_USER"
            assert turn["expect"]["maxWriteCount"] == 0
