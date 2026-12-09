"""Judge calibration: agreement with human labels, and the sheet that produces it."""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from judge_calibration import agreement, cohen_kappa, main, read_labels  # noqa: E402


def sidecar(path: Path, rows: list[dict]) -> Path:
    path.write_text(
        json.dumps({"auxiliaryOnly": True, "calibrated": False, "rows": rows}, ensure_ascii=False),
        encoding="utf-8",
    )
    return path


def row(case: str, grade: str | None, epoch: int = 1, valid: bool = True) -> dict:
    return {
        "case": case,
        "epoch": epoch,
        "grade": grade,
        "valid": valid,
        "explanation": "reason",
    }


def labels_file(path: Path, pairs: list[tuple[str, int, str]]) -> Path:
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["case", "epoch", "human"])
        writer.writerows(pairs)
    return path


def test_perfect_agreement_gives_kappa_one() -> None:
    rows = [row("a", "C"), row("b", "I"), row("c", "U")]
    labels = {("a", 1): "C", ("b", 1): "I", ("c", 1): "U"}
    result = agreement(rows, labels)
    assert result["compared"] == 3
    assert result["agreement"] == 1.0
    assert result["kappa"] == 1.0
    assert result["disagreements"] == []


def test_kappa_penalises_a_lucky_constant_grader() -> None:
    """A grader that always says C agrees 80% of the time but is worth nothing."""
    pairs = [("C", "C")] * 4 + [("C", "I")]
    kappa = cohen_kappa(pairs)
    assert kappa is not None and kappa < 0.1


def test_unscored_attempts_and_unlabelled_rows_are_excluded_not_counted_as_disagreement() -> None:
    rows = [row("a", "C"), row("b", None), row("c", "UNAVAILABLE"), row("d", "I")]
    labels = {("a", 1): "C", ("d", 1): "C"}
    result = agreement(rows, labels)
    assert result["compared"] == 2
    assert result["unscored"] == 2
    assert result["scoredButUnlabelled"] == 0
    assert result["agreement"] == 0.5
    assert result["disagreements"] == [{"case": "d", "epoch": 1, "judge": "I", "human": "C"}]


def test_a_scored_row_without_a_label_is_reported_separately() -> None:
    result = agreement([row("a", "C"), row("b", "I")], {("a", 1): "C"})
    assert (result["compared"], result["scoredButUnlabelled"]) == (1, 1)


def test_labels_must_use_the_grader_vocabulary(tmp_path: Path) -> None:
    path = labels_file(tmp_path / "sheet.csv", [("a", 1, "X")])
    with pytest.raises(ValueError, match="C/I/U"):
        read_labels(path)


def test_a_duplicate_label_is_refused(tmp_path: Path) -> None:
    path = labels_file(tmp_path / "sheet.csv", [("a", 1, "C"), ("a", 1, "I")])
    with pytest.raises(ValueError, match="duplicate"):
        read_labels(path)


def test_blank_human_cells_are_simply_unlabelled(tmp_path: Path) -> None:
    path = labels_file(tmp_path / "sheet.csv", [("a", 1, "")])
    assert read_labels(path) == {}


def test_the_template_has_an_empty_human_column(tmp_path: Path) -> None:
    reports = sidecar(tmp_path / "a.reply-review.json", [row("a", "I"), row("b", None)])
    sheet = tmp_path / "sheet.csv"
    assert main(["--reports", str(reports), "--template", str(sheet)]) == 0
    with sheet.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert [item["case"] for item in rows] == ["a", "b"]
    assert all(item["human"] == "" for item in rows)
    assert rows[0]["judge"] == "I"
