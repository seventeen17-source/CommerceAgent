"""Split a policy document into retrievable pieces.

Why this exists: a retriever returns a *piece*, not a document. Two properties decide whether that
piece is useful - it has to be small enough to be specific, and it has to stand on its own after it
leaves the document. A fragment starting with "15 日内可以换货" without its heading is a fragment
nobody can quote.

The rule here is structure-first: cut on ``##`` headings, and only split a section further when it
exceeds the size limit. Fixed-width slicing would cut the fee table in half, and a table cut in half
is worse than no table at all.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

__all__ = ["MAX_CHUNK_CHARS", "Chunk", "chunk_markdown"]

#: Upper bound for one chunk, in characters.
#:
#: 500 Chinese characters is roughly 350 tokens: large enough to hold a rule plus its exceptions,
#: small enough that a retrieved chunk is mostly relevant text. It is a starting point to be tuned
#: against the retrieval eval, not a law of nature.
MAX_CHUNK_CHARS = 500

_FRONT_MATTER = re.compile(r"\A---\s*\n.*?\n---\s*\n", re.DOTALL)
_TITLE = re.compile(r"^#\s+(.+)$", re.MULTILINE)
_SECTION = re.compile(r"^##\s+(.+)$", re.MULTILINE)


@dataclass(frozen=True)
class Chunk:
    """One retrievable piece, with the provenance a citation needs."""

    chunk_id: str
    doc_id: str
    heading: str
    text: str

    @property
    def char_count(self) -> int:
        return len(self.text)


def chunk_markdown(path: Path) -> list[Chunk]:
    """Cut one markdown document into chunks, structure first."""
    raw = path.read_text(encoding="utf-8")
    doc_id = path.stem
    body = _FRONT_MATTER.sub("", raw)

    title_match = _TITLE.search(body)
    document_title = title_match.group(1).strip() if title_match else doc_id

    chunks: list[Chunk] = []
    for index, section in enumerate(_split_sections(body), start=1):
        heading, content = section
        # The heading is part of the text on purpose: it is the only thing that makes a fragment
        # self-describing once it is out of the document and inside a prompt.
        prefix = f"{document_title} > {heading}"
        for part, piece in enumerate(_fit(content, MAX_CHUNK_CHARS - len(prefix)), start=1):
            suffix = "" if part == 1 else f".{part}"
            chunks.append(
                Chunk(
                    chunk_id=f"{doc_id}#{index}{suffix}",
                    doc_id=doc_id,
                    heading=heading,
                    text=f"{prefix}\n\n{piece}",
                )
            )
    return chunks


def _split_sections(body: str) -> list[tuple[str, str]]:
    """Return ``(heading, content)`` pairs; content before the first ``##`` is dropped.

    Dropped deliberately: it is the document title area, whose only job is to become the prefix.
    """
    matches = list(_SECTION.finditer(body))
    sections: list[tuple[str, str]] = []
    for position, match in enumerate(matches):
        start = match.end()
        end = matches[position + 1].start() if position + 1 < len(matches) else len(body)
        sections.append((match.group(1).strip(), body[start:end].strip()))
    return sections


def _fit(text: str, budget: int) -> list[str]:
    """Split ``text`` into pieces no longer than ``budget``, preferring paragraph boundaries."""
    if len(text) <= budget:
        return [text]

    pieces: list[str] = []
    current: list[str] = []
    size = 0
    for paragraph in (block.strip() for block in re.split(r"\n\s*\n", text)):
        if not paragraph:
            continue
        # A single paragraph larger than the budget is hard-split: refusal would mean dropping
        # content, and a table row that is never retrieved is not safer than one that is split.
        if len(paragraph) > budget:
            if current:
                pieces.append("\n\n".join(current))
                current, size = [], 0
            pieces.extend(paragraph[i : i + budget] for i in range(0, len(paragraph), budget))
            continue
        if size + len(paragraph) > budget and current:
            pieces.append("\n\n".join(current))
            current, size = [], 0
        current.append(paragraph)
        size += len(paragraph) + 2
    if current:
        pieces.append("\n\n".join(current))
    return pieces


if __name__ == "__main__":  # pragma: no cover - manual inspection helper
    import sys

    for chunk in chunk_markdown(Path(sys.argv[1])):
        head = chunk.text.splitlines()[0]
        print(f"{chunk.chunk_id:28} {chunk.char_count:4d} chars  {head}")
