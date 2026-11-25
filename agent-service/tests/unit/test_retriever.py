"""Retrieval behaviour that must not regress when the tokenizer or the scoring changes."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.rag.chunker import chunk_markdown
from app.rag.retriever import LexicalIndex, Retriever, tokenize

DOCUMENT = """# 示例政策

## 1. 时限

自签收次日起 7 日内可以退货，15 日内可以换货。

## 2. 运费

| 原因 | 运费 |
|---|---|
| 商品质量问题 | 商家承担返回运费 |
| 个人原因退货 | 客户承担返回运费 |

## 3. 赠品

有赠品的主商品发生退货时，需将赠品一并退回；赠品未退回，主商品无法全额退款。
"""


def index(tmp_path: Path) -> Retriever:
    path = tmp_path / "policy.md"
    path.write_text(DOCUMENT, encoding="utf-8")
    return Retriever(chunk_markdown(path))


def test_tokenizer_emits_cjk_bigrams_so_words_match_without_a_segmenter() -> None:
    tokens = tokenize("退货政策")

    assert "退货" in tokens
    assert "货政" in tokens
    assert "政策" in tokens


def test_the_matching_section_ranks_first(tmp_path: Path) -> None:
    retriever = index(tmp_path)

    hits = retriever.search("运费谁承担", limit=1)

    assert hits[0].chunk.heading == "2. 运费"


def test_a_question_about_gifts_does_not_return_the_time_limit(tmp_path: Path) -> None:
    retriever = index(tmp_path)

    hits = retriever.search("赠品没退还能全额退款吗", limit=1)

    assert hits[0].chunk.heading == "3. 赠品"


def test_an_unrelated_question_returns_nothing_rather_than_a_bad_best_match(tmp_path: Path) -> None:
    """No match must be distinguishable from a weak match.

    A forced top-1 would be invented evidence: the caller could not tell "nothing matched" from
    "this matched weakly".
    """
    retriever = index(tmp_path)

    assert retriever.search("今天天气怎么样") == []


def test_limit_is_respected(tmp_path: Path) -> None:
    retriever = index(tmp_path)

    assert len(retriever.search("退货", limit=2)) <= 2


def test_an_empty_corpus_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        LexicalIndex([])
