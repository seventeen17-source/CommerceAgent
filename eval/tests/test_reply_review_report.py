"""The reply review summary: merge sidecars, keep annotation away from the business score."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from reply_review import GRADES, NOT_SCORED, load, main, summarise  # noqa: E402


def sidecar(path: Path, rows: list[dict[str, Any]]) -> Path:
    path.write_text(
        json.dumps({"auxiliaryOnly": True, "calibrated": False, "rows": rows}, ensure_ascii=False),
        encoding="utf-8",
    )
    return path


def row(
    case: str,
    grade: str | None,
    *,
    epoch: int = 1,
    valid: bool = True,
    explanation: str = "reason",
) -> dict[str, Any]:
    return {
        "case": case,
        "epoch": epoch,
        "grade": grade,
        "valid": valid,
        "explanation": explanation,
    }


def test_merges_suites_and_counts_every_outcome(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    first = sidecar(
        tmp_path / "novel-branch.reply-review.json", [row("case-a", "C"), row("case-b", "I")]
    )
    second = sidecar(
        tmp_path / "cross-branch.reply-review.json",
        [
            row("case-c", "U"),
            row("case-d", None, valid=False),
            row("case-e", "UNAVAILABLE", valid=False),
        ],
    )
    out = tmp_path / "reply-review.json"
    assert main(["--reports", str(first), str(second), "--out", str(out)]) == 0
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["auxiliaryOnly"] is True
    assert payload["calibrated"] is False
    assert payload["counts"] == {"C": 1, "I": 1, "U": 1, "UNAVAILABLE": 1, NOT_SCORED: 1}
    assert sum(payload["counts"].values()) == len(payload["rows"]) == 5
    printed = capsys.readouterr().out
    assert "not part of the business pass rate" in printed
    # Supported replies are counted, not listed one by one: the table is for what needs attention.
    assert "case-a:" not in printed
    assert "case-b:" in printed and "case-c:" in printed and "case-e:" in printed


def test_repeat_attempts_of_one_case_are_kept_apart(tmp_path: Path) -> None:
    path = sidecar(
        tmp_path / "terminal-window.reply-review.json",
        [row("case-a", "C", epoch=1), row("case-a", "I", epoch=2)],
    )
    rows = load([path])
    assert [(item["case"], item["epoch"], item["grade"]) for item in rows] == [
        ("case-a", 1, "C"),
        ("case-a", 2, "I"),
    ]


def test_the_same_attempt_in_two_reports_is_refused(tmp_path: Path) -> None:
    first = sidecar(tmp_path / "a.reply-review.json", [row("case-a", "C")])
    second = sidecar(tmp_path / "b.reply-review.json", [row("case-a", "C")])
    with pytest.raises(SystemExit) as exc:
        main(["--reports", str(first), str(second)])
    assert exc.value.code == 2


@pytest.mark.parametrize(
    "payload",
    [
        {"rows": [row("case-a", "C")]},  # no auxiliaryOnly marker
        {"auxiliaryOnly": True, "rows": [row("case-a", "X")]},  # unknown grade
        {"auxiliaryOnly": True, "rows": [{"epoch": 1, "grade": "C"}]},  # no case id
        {"auxiliaryOnly": True, "rows": [row("case-a", "C", epoch=0)]},  # bad epoch
        {"auxiliaryOnly": True, "rows": []},  # nothing to summarise
    ],
)
def test_unusable_input_is_rejected(tmp_path: Path, payload: dict[str, Any]) -> None:
    path = tmp_path / "broken.reply-review.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(SystemExit) as exc:
        main(["--reports", str(path)])
    assert exc.value.code == 2


def test_a_missing_sidecar_is_an_error_not_an_empty_table(tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--reports", str(tmp_path / "absent.reply-review.json")])
    assert exc.value.code == 2


def test_summarise_uses_the_scorer_vocabulary() -> None:
    assert set(GRADES) == {"C", "I", "U", "UNAVAILABLE"}
    counts = summarise([{"grade": "C"}, {"grade": None}, {"grade": "UNAVAILABLE"}])
    assert counts == {"C": 1, "I": 0, "U": 0, "UNAVAILABLE": 1, NOT_SCORED: 1}
