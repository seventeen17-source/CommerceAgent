"""Score the frozen CommerceAgent core reports; compare the same cases."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "eval/datasets/benchmark_core_v1.json"


def load(manifest, paths):
    if len(paths) != len(manifest["suites"]):
        raise ValueError("provide every report in manifest suite order")
    all_cases = {}
    details = []
    repeats = set()
    for suite, path in zip(manifest["suites"], paths, strict=True):
        dataset = ROOT / suite["dataset"]
        if hashlib.sha256(dataset.read_bytes()).hexdigest() != suite["sha256"]:
            raise ValueError(f"dataset hash changed: {dataset}")
        if dataset.suffix == ".json":
            ids = [
                case["scenarioId"]
                for case in json.loads(dataset.read_text(encoding="utf-8"))["cases"]
            ]
        else:
            ids = re.findall(
                r"^\s+- scenarioId:\s*([A-Za-z0-9_-]+)\s*$",
                dataset.read_text(encoding="utf-8"),
                re.MULTILINE,
            )
        if len(ids) != suite["cases"] or len(set(ids)) != len(ids):
            raise ValueError(f"invalid scenario list: {dataset}")
        report = json.loads(path.read_text(encoding="utf-8"))
        if Path(report.get("dataset", "")).name != dataset.name:
            raise ValueError(f"{path}: dataset does not match {dataset.name}")
        repeat = int(report["repeat"])
        repeats.add(repeat)
        observed = {}
        passed = graded = infra = 0
        for case in report["cases"]:
            name = case["scenarioId"]
            if name in observed or name in all_cases:
                raise ValueError(f"duplicate scenarioId: {name}")
            p, n, e = (int(case[k]) for k in ("passed", "total", "infrastructure"))
            if p < 0 or n < p or e < 0 or n + e != repeat:
                raise ValueError(f"{path}: invalid attempts for {name}")
            observed[name] = (p, n)
            passed += p
            graded += n
            infra += e
        if set(observed) != set(ids):
            raise ValueError(
                f"{path}: missing {sorted(set(ids) - set(observed))}; extra {sorted(set(observed) - set(ids))}"
            )
        all_cases.update(observed)
        details.append(
            {
                "suite": suite["name"],
                "passed": passed,
                "graded": graded,
                "infrastructure": infra,
            }
        )
    if len(repeats) != 1:
        raise ValueError("suite repeat counts differ")
    passed = sum(row["passed"] for row in details)
    graded = sum(row["graded"] for row in details)
    infra = sum(row["infrastructure"] for row in details)
    if infra or not graded:
        raise ValueError("infrastructure attempts or no graded attempts; rerun")
    repeat = repeats.pop()
    fully_graded = [name for name, (_passed, total) in all_cases.items() if total == repeat]
    pass_at_k = (
        sum(1 for name in fully_graded if all_cases[name][0] == repeat) / len(fully_graded)
        if fully_graded
        else 0.0
    )
    return {
        "benchmarkId": manifest["benchmarkId"],
        "repeat": repeat,
        "passed": passed,
        "graded": graded,
        "score": passed / graded,
        "passAtK": pass_at_k,
        "casesFullyGraded": len(fully_graded),
        "infrastructure": infra,
        "suites": details,
        "cases": all_cases,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=MANIFEST)
    parser.add_argument("--reports", type=Path, nargs="+", required=True)
    parser.add_argument("--baseline", type=Path, nargs="+")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    try:
        manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
        current = load(manifest, args.reports)
        before = load(manifest, args.baseline) if args.baseline else None
        if before and before["repeat"] != current["repeat"]:
            raise ValueError("baseline and candidate repeats differ")
        if before and before["cases"].keys() != current["cases"].keys():
            raise ValueError("baseline and candidate cases differ")
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        parser.error(str(exc))
    result = {"candidate": current}
    print(
        f"{current['benchmarkId']}: {current['passed']}/{current['graded']} = {current['score']:.2%}"
    )
    print(
        f"pass^{current['repeat']}: {current['passAtK']:.2%} "
        f"over {current['casesFullyGraded']} cases × {current['repeat']} attempts"
    )
    if before:
        delta = (current["score"] - before["score"]) * 100
        improved = sorted(
            k for k in current["cases"] if current["cases"][k][0] > before["cases"][k][0]
        )
        regressed = sorted(
            k for k in current["cases"] if current["cases"][k][0] < before["cases"][k][0]
        )
        result.update(
            baseline=before,
            deltaPercentagePoints=delta,
            improved=improved,
            regressed=regressed,
        )
        print(f"baseline: {before['passed']}/{before['graded']} = {before['score']:.2%}")
        print(f"delta: {delta:+.2f} percentage points; improved={improved}; regressed={regressed}")
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
