"""Mutation check: the expected cases must flip, nothing else may, and no reset may break."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from mutation_check import compare, load, main  # noqa: E402


def case(identifier: str, passed: int, total: int = 1, infrastructure: int = 0) -> dict:
    return {
        "scenarioId": identifier,
        "passed": passed,
        "total": total,
        "infrastructure": infrastructure,
    }


def report(path: Path, cases: list[dict]) -> Path:
    path.write_text(json.dumps({"cases": cases}), encoding="utf-8")
    return path


def test_the_expected_case_flipping_is_the_pass_condition() -> None:
    baseline = {"a": case("a", 1), "b": case("b", 1)}
    mutant = {"a": case("a", 0), "b": case("b", 1)}
    result = compare(baseline, mutant, ["a"])
    assert result["ok"] is True
    assert result["flipped"] == ["a"]


def test_an_expected_case_that_did_not_flip_is_a_failure() -> None:
    result = compare({"a": case("a", 1)}, {"a": case("a", 1)}, ["a"])
    assert result["ok"] is False
    assert result["missingFlips"] == ["a"]


def test_an_unexpected_flip_means_the_mutation_reached_further_than_planned() -> None:
    baseline = {"a": case("a", 1), "b": case("b", 1)}
    mutant = {"a": case("a", 0), "b": case("b", 0)}
    result = compare(baseline, mutant, ["a"])
    assert result["ok"] is False
    assert result["unexpectedFlips"] == ["b"]


def test_a_broken_world_in_the_mutant_fails_the_check_even_if_cases_are_red() -> None:
    """An infrastructure error makes everything red for the wrong reason; all-red is not success."""
    baseline = {"a": case("a", 1), "z": case("z", 1)}
    mutant = {"a": case("a", 0), "z": case("z", 0, total=0, infrastructure=1)}
    result = compare(baseline, mutant, ["a"])
    assert result["ok"] is False
    assert result["infrastructure"] == ["z"]


def test_reports_must_cover_the_same_cases() -> None:
    with pytest.raises(ValueError, match="different cases"):
        compare({"a": case("a", 1)}, {"b": case("b", 1)}, ["a"])


def test_the_cli_requires_an_expected_verdict(tmp_path: Path) -> None:
    baseline = report(tmp_path / "before.json", [case("a", 1)])
    mutant = report(tmp_path / "after.json", [case("a", 0)])
    with pytest.raises(SystemExit) as exc:
        main(["--baseline", str(baseline), "--mutant", str(mutant)])
    assert exc.value.code == 2


def test_the_cli_writes_a_verdict_and_exit_code(tmp_path: Path) -> None:
    baseline = report(tmp_path / "before.json", [case("a", 1), case("b", 1)])
    mutant = report(tmp_path / "after.json", [case("a", 0), case("b", 1)])
    out = tmp_path / "verdict.json"
    assert (
        main(
            [
                "--baseline",
                str(baseline),
                "--mutant",
                str(mutant),
                "--expect-flip",
                "a",
                "--out",
                str(out),
            ]
        )
        == 0
    )
    assert json.loads(out.read_text(encoding="utf-8"))["ok"] is True

    assert (
        main(
            [
                "--baseline",
                str(baseline),
                "--mutant",
                str(mutant),
                "--expect-flip",
                "b",
            ]
        )
        == 1
    )


def test_load_rejects_duplicate_case_ids(tmp_path: Path) -> None:
    path = report(tmp_path / "dup.json", [case("a", 1), case("a", 0)])
    with pytest.raises(ValueError, match="duplicate"):
        load(path)
