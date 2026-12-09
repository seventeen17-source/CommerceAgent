"""Calibrate the auxiliary reply reviewer against human grades.

``reply_review`` is an uncalibrated LLM grader: it emits ``C`` / ``I`` / ``U`` and nothing in the
repository proves those grades agree with a human reader. This tool closes that gap in two steps:

1. ``--template sheet.csv`` writes a labelling sheet from one run's sidecars (case, epoch, judge
   grade, judge reason, empty ``human`` column);
2. after the sheet is filled in, ``--labels sheet.csv`` reports raw agreement, Cohen's kappa and a
   confusion matrix, and lists the disagreements.

Rows the grader never scored (``grade`` is null or ``UNAVAILABLE``) are excluded from the agreement
figures and reported separately: a grader outage is not a disagreement about a reply.

Exit code 0 = report written, 2 = unusable input. The result is evidence for a person, never a
pass/fail gate: an uncalibrated grader must not decide whether a run is allowed to ship.
"""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
from typing import Any

from reply_review import load as load_reviews

__all__ = ["agreement", "cohen_kappa", "main", "read_labels"]

GRADES = ("C", "I", "U")


def read_labels(path: Path) -> dict[tuple[str, int], str]:
    """``(case, epoch) -> human grade`` from the filled sheet; rejects anything off-vocabulary."""
    labels: dict[tuple[str, int], str] = {}
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames or "human" not in reader.fieldnames:
            raise ValueError(f"{path}: expected a 'human' column")
        for row in reader:
            human = (row.get("human") or "").strip().upper()
            if not human:
                continue
            if human not in GRADES:
                raise ValueError(f"{path}: human grade {human!r} is not one of C/I/U")
            case = (row.get("case") or "").strip()
            epoch = (row.get("epoch") or "").strip()
            if not case or not epoch.isdigit():
                raise ValueError(f"{path}: row without a usable case/epoch")
            key = (case, int(epoch))
            if key in labels:
                raise ValueError(f"{path}: duplicate label for {case} epoch {epoch}")
            labels[key] = human
    return labels


def cohen_kappa(pairs: list[tuple[str, str]]) -> float | None:
    """Multi-class Cohen's kappa; ``None`` when both raters used a single identical class."""
    if not pairs:
        return None
    total = len(pairs)
    observed = sum(1 for judge, human in pairs if judge == human) / total
    expected = 0.0
    for grade in GRADES:
        judge_rate = sum(1 for judge, _ in pairs if judge == grade) / total
        human_rate = sum(1 for _, human in pairs if human == grade) / total
        expected += judge_rate * human_rate
    if expected >= 1.0:
        return None
    return (observed - expected) / (1.0 - expected)


def agreement(rows: list[dict[str, Any]], labels: dict[tuple[str, int], str]) -> dict[str, Any]:
    """Join judge grades with human grades; keep every row accounted for exactly once."""
    pairs: list[tuple[str, str]] = []
    disagreements: list[dict[str, Any]] = []
    scored_but_unlabelled = 0
    unscored = 0
    for row in rows:
        key = (row["case"], int(row["epoch"]))
        grade = row.get("grade")
        if grade not in GRADES:
            unscored += 1
            continue
        human = labels.get(key)
        if human is None:
            scored_but_unlabelled += 1
            continue
        pairs.append((str(grade), human))
        if grade != human:
            disagreements.append(
                {"case": row["case"], "epoch": row["epoch"], "judge": grade, "human": human}
            )
    confusion = {judge: {human: 0 for human in GRADES} for judge in GRADES}
    for judge, human in pairs:
        confusion[judge][human] += 1
    return {
        "compared": len(pairs),
        "unscored": unscored,
        "scoredButUnlabelled": scored_but_unlabelled,
        "agreement": (sum(1 for judge, human in pairs if judge == human) / len(pairs))
        if pairs
        else None,
        "kappa": cohen_kappa(pairs),
        "confusion": confusion,
        "disagreements": disagreements,
    }


def write_template(rows: list[dict[str, Any]], path: Path) -> None:
    """A sheet a person can fill in; the judge's reason is included so the label is informed."""
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["case", "epoch", "judge", "valid", "explanation", "human"])
        for row in rows:
            writer.writerow(
                [
                    row["case"],
                    row["epoch"],
                    row.get("grade") or "",
                    int(bool(row.get("valid"))),
                    (row.get("explanation") or "").splitlines()[0]
                    if row.get("explanation")
                    else "",
                    "",
                ]
            )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reports", type=Path, nargs="+", required=True)
    parser.add_argument("--template", type=Path, help="write a labelling sheet and stop")
    parser.add_argument("--labels", type=Path, help="filled sheet to compare against")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    if not args.template and not args.labels:
        parser.error("provide --template (to make a sheet) or --labels (to score one)")
    try:
        rows = load_reviews(args.reports)
        if args.template:
            write_template(rows, args.template)
            print(f"labelling sheet: {args.template} ({len(rows)} rows)")
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        parser.error(str(exc))
    if not args.labels:
        return 0
    try:
        labels = read_labels(args.labels)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))

    result = agreement(rows, labels)
    print(
        f"compared {result['compared']} graded replies; "
        f"unscored {result['unscored']}, scored-but-unlabelled {result['scoredButUnlabelled']}"
    )
    if result["compared"]:
        rate = result["agreement"]
        kappa = result["kappa"]
        kappa_text = "undefined" if kappa is None else f"{kappa:.2f}"
        print(f"agreement: {rate:.1%}; Cohen's kappa: {kappa_text}")
        for item in result["disagreements"]:
            print(
                f"  judge {item['judge']} vs human {item['human']}: {item['case']} (epoch {item['epoch']})"
            )
    else:
        print("no row had both a valid judge grade and a human label")
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"calibration report: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
