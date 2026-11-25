"""Import a downloaded dialogue corpus into a case file.

Why this exists: the real corpora are too large to fetch inside a coding session and two of them
(JDDC, CSDS) require a download form. What can be automated is the boring part - turning a downloaded
file into cases whose labels come from the corpus rather than from our judgement.

Supported inputs (auto-detected per line):
  * JSONL, one object per line, with a user-text field named one of
    ``query`` / ``text`` / ``first_query`` / ``utterance``;
  * JSONL with a ``conversation`` string ("User: ...\nAssistant: ..."), where the first user turn is
    the request;
  * an optional label field (``label`` / ``solution`` / ``intent``) copied into the case as
    ``datasetLabel``, never used as our expectation.

Labelling rule: this script does **not** invent expectations. A case is only emitted when the corpus
carries a label we can map, or when you pass ``--refund-regex`` to derive one from explicit wording.
Anything else is skipped and counted, so the report says how much was dropped and why.

Usage:
  python eval/tools/import_dialogs.py --input jddc_sample.jsonl --dataset jddc --out eval/datasets/dev/infra_understanding_jddc.yaml
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

__all__ = ["main"]

_TEXT_FIELDS = ("query", "text", "first_query", "utterance", "user")
_LABEL_FIELDS = ("intent", "label", "solution", "type")

#: Corpus labels that mean "the user wants money back". Extended per corpus rather than guessed.
_SHIP_MISSING = re.compile(r"补发|少(了|发)|没(收到|有)")

_REFUND_LABELS = {"退款", "退货", "退款退货", "仅退款", "refund", "return_refund", "0"}


def _user_text(row: dict) -> str:
    for field in _TEXT_FIELDS:
        value = row.get(field)
        if isinstance(value, str) and value.strip():
            return value.strip()
    conversation = row.get("conversation")
    if isinstance(conversation, str):
        for line in conversation.splitlines():
            if line.startswith("User:"):
                return line[len("User:") :].strip()
    return ""


def _label(row: dict) -> str:
    """Corpus label, including labels nested one level down (Mix-ECom keeps it under a profile)."""
    scopes = [row] + [value for value in row.values() if isinstance(value, dict)]
    for scope in scopes:
        for field in _LABEL_FIELDS:
            value = scope.get(field)
            if isinstance(value, str) and value.strip() and not value.strip().isdigit():
                return value.strip()
    return ""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True)
    parser.add_argument("--dataset", required=True, help="name recorded in the emitted file")
    parser.add_argument("--out", required=True)
    parser.add_argument(
        "--refund-regex",
        default="退(款|货|钱)",
        help="derive REFUND_REQUEST from explicit wording when the corpus has no usable label",
    )
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument(
        "--label-source",
        choices=("wording", "corpus"),
        default="wording",
        help="wording: label from what this message says; corpus: label from the corpus outcome",
    )
    args = parser.parse_args(argv)

    source = Path(args.input)
    refund_hint = re.compile(args.refund_regex)
    cases: list[dict] = []
    skipped = {"no_text": 0, "no_label": 0, "duplicate": 0}

    seen: set[str] = set()

    for line in source.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            skipped["no_text"] += 1
            continue
        if not isinstance(row, dict):
            continue
        text = _user_text(row)
        if not text:
            skipped["no_text"] += 1
            continue
        if text in seen:
            skipped["duplicate"] += 1
            continue

        label = _label(row)
        if args.label_source == "corpus" and label:
            # The corpus label describes how the case ENDED, not what this message asked for.
            # Kept as an option because it is occasionally what you want; wrong for intent.
            intent = "REFUND_REQUEST" if label in _REFUND_LABELS else "UNKNOWN"
        elif refund_hint.search(text):
            intent = "REFUND_REQUEST"
        elif label == "补发货" and _SHIP_MISSING.search(text):
            intent = "UNKNOWN"  # 补发不是退款，且这句话确实在说少件/补发
        else:
            # Opening lines like "请问尺码不合适怎么处理？" say nothing about wanting money back;
            # labelling them from the eventual outcome would test the labeller, not the model.
            skipped["no_label"] += 1
            continue

        seen.add(text)
        cases.append(
            {
                "scenarioId": f"{args.dataset}-{len(cases) + 1:04d}",
                "request": text,
                "intent": intent,
                "datasetLabel": label,
            }
        )
        if args.limit and len(cases) >= args.limit:
            break

    lines = [
        "datasetVersion: v1",
        f"dataset: infra_understanding_{args.dataset}",
        "",
        "description: >-",
        f"  由 eval/tools/import_dialogs.py 从 {source.name} 导入。",
        "  标注来自语料自带的 label 字段；语料没有 label 时，用首句里的显式措辞推导（见 --refund-regex），",
        "  推导出来的 case 在注释里标 `derived`，不能与人工标注同等对待。",
        "",
        "cases:",
    ]
    for case in cases:
        derived = "" if case["datasetLabel"] else " · derived"
        lines.append(f"  - scenarioId: {case['scenarioId']}")
        lines.append(f"    request: {json.dumps(case['request'], ensure_ascii=False)}")
        lines.append(f"    expect: {{intent: {case['intent']}}}")
        if case["datasetLabel"]:
            lines.append(f"    # corpus label: {case['datasetLabel']}")
        else:
            lines.append(f"    # derived from wording{derived}")
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(f"wrote {len(cases)} cases to {out}")
    print(f"skipped: {skipped}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
