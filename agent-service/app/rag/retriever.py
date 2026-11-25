"""Lexical retrieval over policy chunks (BM25), with no embedding service in the loop.

Why lexical first: the provider answers 404 for every embedding model name we tried, so a vector
index would need either a second vendor or a local model. Neither is required to answer the
question this step has to answer - "does retrieval find the right section at all". Starting lexical
also gives the vector retriever something honest to be compared against later.

Chinese has no spaces, so tokens are character unigrams plus bigrams: "退货" matches "退货政策"
without a segmenter, and a bigram keeps "七天" from matching "七十天". A word segmenter would score
better and cost a dependency; that trade is deferred until the retrieval eval says it matters.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from app.rag.chunker import Chunk, chunk_markdown

__all__ = ["Hit", "LexicalIndex", "Retriever", "load_chunks", "tokenize"]

_TOKEN = re.compile(r"[a-z0-9]+|[\u4e00-\u9fff]+")

#: Standard BM25 constants. Defaults, not tuned: tuning them before there is a retrieval eval would
#: be fitting numbers to vibes.
_K1 = 1.2
_B = 0.75


def tokenize(text: str) -> list[str]:
    """Lowercased ASCII words, plus CJK unigrams and bigrams."""
    tokens: list[str] = []
    for match in _TOKEN.finditer(text.lower()):
        piece = match.group(0)
        if piece[0].isascii():
            tokens.append(piece)
            continue
        tokens.extend(piece)
        tokens.extend(piece[i : i + 2] for i in range(len(piece) - 1))
    return tokens


@dataclass(frozen=True)
class Hit:
    """One retrieved chunk and why it scored what it did."""

    chunk: Chunk
    score: float

    @property
    def preview(self) -> str:
        body = self.chunk.text.split("\n\n", 1)
        return body[1][:60].replace("\n", " ") if len(body) > 1 else self.chunk.text[:60]


class LexicalIndex:
    """BM25 index over a fixed set of chunks."""

    def __init__(self, chunks: list[Chunk]) -> None:
        if not chunks:
            raise ValueError("cannot build an index over zero chunks")
        self._chunks = chunks
        self._term_freqs = [Counter(tokenize(chunk.text)) for chunk in chunks]
        self._lengths = [sum(freqs.values()) for freqs in self._term_freqs]
        self._average_length = sum(self._lengths) / len(self._lengths)
        document_frequency: Counter[str] = Counter()
        for freqs in self._term_freqs:
            document_frequency.update(freqs.keys())
        self._document_frequency = document_frequency
        self._total = len(chunks)

    def search(self, question: str, *, limit: int = 3) -> list[Hit]:
        query_terms = tokenize(question)
        scored: list[Hit] = []
        for position, chunk in enumerate(self._chunks):
            score = sum(
                self._idf(term) * self._term_score(position, term)
                for term in query_terms
                if term in self._term_freqs[position]
            )
            if score > 0:
                scored.append(Hit(chunk=chunk, score=score))
        scored.sort(key=lambda hit: hit.score, reverse=True)
        return scored[:limit]

    def _idf(self, term: str) -> float:
        frequency = self._document_frequency.get(term, 0)
        return math.log(1 + (self._total - frequency + 0.5) / (frequency + 0.5))

    def _term_score(self, position: int, term: str) -> float:
        frequency = self._term_freqs[position][term]
        length = self._lengths[position]
        norm = _K1 * (1 - _B + _B * length / self._average_length)
        return frequency * (_K1 + 1) / (frequency + norm)


class Retriever:
    """Load every policy document under a directory and search across them."""

    def __init__(self, chunks: list[Chunk]) -> None:
        self._index = LexicalIndex(chunks)

    @classmethod
    def from_directory(cls, directory: Path) -> Retriever:
        return cls(load_chunks(directory))

    def search(self, question: str, *, limit: int = 3) -> list[Hit]:
        return self._index.search(question, limit=limit)


def load_chunks(directory: Path) -> list[Chunk]:
    chunks: list[Chunk] = []
    for path in sorted(directory.glob("*.md")):
        chunks.extend(chunk_markdown(path))
    if not chunks:
        raise ValueError(f"no policy documents under {directory}")
    return chunks


if __name__ == "__main__":  # pragma: no cover - manual inspection helper
    import sys

    root = Path(__file__).resolve().parents[3] / "knowledge" / "policies"
    retriever = Retriever.from_directory(root)
    for hit in retriever.search(sys.argv[1]):
        print(f"{hit.score:6.2f}  {hit.chunk.chunk_id:28} {hit.preview}")
