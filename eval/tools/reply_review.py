"""Summarise the auxiliary reply review into one readable table.

``eval/inspect_tasks/run.py`` writes one sidecar per dataset (``<report>.reply-review.json``) when
the reply review is enabled. A batch is several datasets, so the grades arrive in several files;
this tool merges them so a 43-case batch can be read at once.

The grades are ``C`` (every material claim is supported by the observed rows), ``I`` (a material
claim contradicts them), ``U`` (the evidence was not enough to decide), ``UNAVAILABLE`` (the grader
call itself failed), or ``None`` (the attempt ended before the grader ran). They are annotation
from an uncalibrated grader: nothing here feeds ``score.json``, the regression gate, or any
published pass rate. Exit code 0 = summarised, 2 = unusable input.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

__all__ = ["GRADES", "load", "main", "summarise"]

#: Grades the scorer itself can emit. ``UNAVAILABLE`` is a grader failure, not a verdict on a reply.
GRADES = ("C", "I", "U", "UNAVAILABLE")
#: Key used for attempts that never reached the grader, so the counts always add up to the rows.
NOT_SCORED = "not scored"


def load(paths: list[Path]) -> list[dict[str, Any]]:
    """Merge sidecars, rejecting anything that could quietly double-count an attempt."""
    rows: list[dict[str, Any]] = []
    seen: set[tuple[str, int]] = set()
    for path in paths:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if payload.get("auxiliaryOnly") is not True:
            raise ValueError(f"{path}: not a reply review sidecar")
        for row in payload.get("rows") or []:
            if not isinstance(row, dict):
                raise ValueError(f"{path}: row is not an object")
            case = row.get("case")
            epoch = row.get("epoch")
            if not isinstance(case, str) or not case:
                raise ValueError(f"{path}: row without a case id")
            if not isinstance(epoch, int) or epoch < 1:
                raise ValueError(f"{path}: row without an epoch")
            grade = row.get("grade")
            if grade is not None and grade not in GRADES:
                raise ValueError(f"{path}: unexpected grade {grade!r}")
            if (case, epoch) in seen:
                raise ValueError(f"{path}: duplicate attempt {case} epoch {epoch}")
            seen.add((case, epoch))
            rows.append(
                {
                    "case": case,
                    "epoch": epoch,
                    "grade": grade,
                    "valid": bool(row.get("valid")),
                    "explanation": str(row.get("explanation") or ""),
                }
            )
    if not rows:
        raise ValueError("no reply review rows found")
    return rows


def summarise(rows: list[dict[str, Any]]) -> dict[str, int]:
    """Counts per outcome. ``not scored`` keeps the total equal to the number of attempts."""
    counts = {grade: 0 for grade in GRADES}
    counts[NOT_SCORED] = 0
    for row in rows:
        counts[str(row["grade"]) if row["grade"] is not None else NOT_SCORED] += 1
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reports", type=Path, nargs="+", required=True)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    try:
        rows = load(args.reports)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        parser.error(str(exc))
    counts = summarise(rows)
    summary = " ".join(f"{name} {count}" for name, count in counts.items())
    print(
        f"reply review (auxiliary, uncalibrated, not part of the business pass rate): {len(rows)}"
    )
    print(summary)
    for row in rows:
        if row["grade"] in ("I", "U", "UNAVAILABLE") or row["grade"] is None:
            grade = NOT_SCORED if row["grade"] is None else row["grade"]
            # The grader's completion ends with its own ``GRADE:`` line; the table keeps the reason.
            reason = (
                row["explanation"].strip().splitlines()[0] if row["explanation"].strip() else ""
            )
            print(f"  {grade:<11} {row['case']}: {reason}")
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(
            json.dumps(
                {
                    "auxiliaryOnly": True,
                    "calibrated": False,
                    "counts": counts,
                    "rows": rows,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        print(f"reply review report: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
