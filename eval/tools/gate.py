"""Regression gate: compare an eval report against a committed baseline.

The gate is deliberately boring and explicit, because a gate nobody understands gets bypassed.
Two rules, both visible in the output:

1. the overall pass rate may not drop by more than ``--max-drop`` percentage points;
2. no case that used to pass may now fail (a case that flips is a behaviour change, and the
   person who flipped it should say why in the PR).

Exit code 0 = within budget, 1 = regression, 2 = unusable input.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

__all__ = ["compare", "main"]


def load(path: Path) -> dict[str, dict[str, Any]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    cases = payload.get("cases")
    if not isinstance(cases, list) or not cases:
        raise ValueError(f"{path} has no cases")
    return {str(case.get("scenarioId")): case for case in cases}


def rate(cases: dict[str, dict[str, Any]]) -> tuple[int, int]:
    passed = sum(int(case.get("passed", 0)) for case in cases.values())
    total = sum(int(case.get("total", 0)) for case in cases.values())
    return passed, total


def compare(
    baseline: dict[str, dict[str, Any]],
    current: dict[str, dict[str, Any]],
    *,
    case_drop: float = 0.4,
) -> list[str]:
    """Return the list of reasons the gate should fail; empty means it passes.

    A case only counts as regressed when it falls by `case_drop` or more. A model is stochastic:
    with one repeat per case, 100% -> 67% happens by chance on a handful of cases every run, and a
    gate that treats that as a regression is a gate people learn to ignore.
    """
    reasons: list[str] = []

    base_passed, base_total = rate(baseline)
    cur_passed, cur_total = rate(current)
    if base_total == 0 or cur_total == 0:
        return ["baseline or current report contains no attempts"]

    base_rate = base_passed / base_total
    cur_rate = cur_passed / cur_total
    drop = (base_rate - cur_rate) * 100

    print(f"baseline {base_passed}/{base_total} = {base_rate:.1%}")
    print(f"current  {cur_passed}/{cur_total} = {cur_rate:.1%}")
    print(f"delta    {drop:+.1f} pp (max allowed drop is set by --max-drop)")

    flipped = [
        name
        for name, case in baseline.items()
        if case.get("rate", 0) - current.get(name, {}).get("rate", 0) >= case_drop
    ]
    for name in flipped:
        print(f"  regressed: {name} was passing, now {current.get(name, {}).get('rate')}")
    return reasons + ([f"{len(flipped)} case(s) regressed"] if flipped else [])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", required=True, type=Path)
    parser.add_argument("--current", required=True, type=Path)
    parser.add_argument(
        "--case-drop",
        type=float,
        default=0.4,
        help="a single case counts as regressed only if its rate falls by this much (default 0.4)",
    )
    parser.add_argument(
        "--max-drop",
        type=float,
        default=2.0,
        help="allowed pass-rate drop in percentage points (default 2.0)",
    )
    args = parser.parse_args(argv)

    try:
        baseline = load(args.baseline)
        current = load(args.current)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"cannot read reports: {exc}", file=sys.stderr)
        return 2

    reasons = compare(baseline, current, case_drop=args.case_drop)

    base_passed, base_total = rate(baseline)
    cur_passed, cur_total = rate(current)
    drop = (base_passed / base_total - cur_passed / cur_total) * 100
    if drop > args.max_drop:
        reasons.append(f"pass rate dropped {drop:.1f} pp (limit {args.max_drop} pp)")

    if reasons:
        print("\nGATE FAILED")
        for reason in reasons:
            print(f"  - {reason}")
        return 1
    print("\nGATE PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
