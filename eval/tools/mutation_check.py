"""Compare a baseline run with a mutated run: did the mutations make the right cases go red?

A mutation test is only meaningful if you say, up front, which cases *must* fail once the policy is
deliberately broken. This tool reads two task-level reports (the same shape ``runner.py --out`` writes)
and checks three things:

1. every ``--expect-flip`` case passed before and fails now;
2. no other case changed (an unexpected flip means the mutation has a wider blast radius than the
   case set is supposed to have);
3. the mutant did not turn into an infrastructure failure (a broken reset would make everything red
   for the wrong reason, and "all red" would look like a successful mutation test).

Exit code 0 = every expectation held, 1 = it did not, 2 = unusable input. This is a verification tool
for a deliberate experiment, never part of the normal regression gate.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

__all__ = ["compare", "load", "main"]


def load(path: Path) -> dict[str, dict[str, Any]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    cases = payload.get("cases")
    if not isinstance(cases, list) or not cases:
        raise ValueError(f"{path} has no cases")
    observed: dict[str, dict[str, Any]] = {}
    for case in cases:
        name = str(case.get("scenarioId"))
        if not name or name in observed:
            raise ValueError(f"{path}: missing or duplicate scenarioId")
        observed[name] = case
    return observed


def compare(
    baseline: dict[str, dict[str, Any]],
    mutant: dict[str, dict[str, Any]],
    expected: list[str],
) -> dict[str, Any]:
    """Return the verdict; ``ok`` is false when an expectation did not hold."""
    if set(baseline) != set(mutant):
        raise ValueError("baseline and mutant cover different cases")

    def passed(case: dict[str, Any]) -> bool:
        return int(case["passed"]) == int(case["total"]) and int(case["total"]) > 0

    infrastructure = [
        name
        for name, case in mutant.items()
        if int(case.get("infrastructure", 0)) > 0 and int(case["total"]) == 0
    ]
    flipped = [name for name in baseline if passed(baseline[name]) and not passed(mutant[name])]
    missing = [name for name in expected if name not in flipped]
    unexpected = sorted(set(flipped) - set(expected))
    unknown = [name for name in expected if name not in baseline]
    return {
        "expected": list(expected),
        "flipped": sorted(flipped),
        "missingFlips": missing + unknown,
        "unexpectedFlips": unexpected,
        "infrastructure": infrastructure,
        "ok": not missing and not unexpected and not unknown and not infrastructure,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--mutant", type=Path, required=True)
    parser.add_argument(
        "--expect-flip",
        action="append",
        default=[],
        help="scenarioId that must pass in the baseline and fail under the mutation; repeat",
    )
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    if not args.expect_flip:
        parser.error(
            "name at least one --expect-flip case; a mutation with no expected verdict proves nothing"
        )
    try:
        result = compare(load(args.baseline), load(args.mutant), args.expect_flip)
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        parser.error(str(exc))

    print(f"expected flips: {len(args.expect_flip)}; observed: {len(result['flipped'])}")
    for name in result["missingFlips"]:
        print(f"  NOT FLIPPED  {name}")
    for name in result["unexpectedFlips"]:
        print(f"  UNEXPECTED   {name}")
    for name in result["infrastructure"]:
        print(f"  INFRA        {name}")
    print("mutation check: " + ("OK" if result["ok"] else "FAILED"))
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"report: {args.out}")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
