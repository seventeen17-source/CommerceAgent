"""Add read-only Run details to a separate copy of an existing Inspect log.

This command does not run evaluations, reset fixtures, or call a model. Original scores,
model usage and input/output are preserved. GET snapshots are marked with retrieval time.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

_EVAL_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_EVAL_DIR))

from inspect_ai.event import InfoEvent  # noqa: E402
from inspect_ai.log import read_eval_log, write_eval_log  # noqa: E402

from inspect_tasks.details import (  # noqa: E402
    DETAILS_KEY,
    SOURCE_PREFIX,
    collect_details,
    detail_sections,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    args = parser.parse_args(argv)
    source = args.log.resolve()
    output = source.with_name(source.stem + "-agent-details.eval")
    if output.exists():
        raise SystemExit(f"Output already exists; preserving it: {output}")
    log = read_eval_log(str(source), resolve_attachments=True)
    if log.status == "started":
        raise SystemExit("Wait for the evaluation to finish before adding details.")
    if not log.samples:
        raise SystemExit("Log contains no samples.")
    errors = 0
    for sample in log.samples:
        case = (sample.metadata or {}).get("case")
        observed = dict((sample.store or {}).get("commerce_outcome") or {})
        if not case or not observed:
            raise SystemExit(f"Sample {sample.id}: missing CommerceAgent case/outcome metadata")
        details = collect_details(case, tuple(observed.get("run_ids") or ()))
        details["enriched_from"] = source.name
        sample.metadata = {**(sample.metadata or {}), DETAILS_KEY: details}
        observed.setdefault("reply", sample.output.completion)
        # Replace only our presentation events in this new copy; preserve model/score events.
        sample.events = [
            event
            for event in sample.events
            if not (isinstance(event, InfoEvent) and (event.source or "").startswith(SOURCE_PREFIX))
        ]
        for title, content in detail_sections(case, observed, details):
            sample.events.append(
                InfoEvent(
                    source=SOURCE_PREFIX + title,
                    data=content,
                    # Keep recorded evaluation timing; actual retrieval time is in details above.
                    timestamp=sample.completed_at or sample.started_at,
                    working_start=sample.working_time or 0,
                    metadata={"read_only_enrichment": True, "observed_at": details["observed_at"]},
                )
            )
        incomplete = bool(details["errors"] or any(run["errors"] for run in details["runs"]))
        errors += int(incomplete)
        print(f"{sample.id}: {'partial details' if incomplete else 'details added'}", flush=True)
    # A separately named copy is evidence enrichment, not another evaluation attempt.
    write_eval_log(log, str(output))
    print(f"Inspect enriched copy: {output}", flush=True)
    print(
        "Open the -agent-details.eval copy, then TRANSCRIPT. No model calls were made.", flush=True
    )
    return 2 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
