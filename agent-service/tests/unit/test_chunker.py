"""Chunking rules: structure first, self-contained pieces, and a hard size ceiling."""

from __future__ import annotations

from pathlib import Path

from app.rag.chunker import MAX_CHUNK_CHARS, chunk_markdown

SAMPLE = """---
source: https://example.test/policy
---

# 示例售后政策

## 1. 时限

自签收次日起 7 日内可退货。

## 2. 费用

| 原因 | 运费 |
|---|---|
| 质量问题 | 商家承担 |
| 个人原因 | 客户承担 |
"""


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "policy.md"
    path.write_text(text, encoding="utf-8")
    return path


def test_each_section_becomes_one_chunk_carrying_its_heading(tmp_path: Path) -> None:
    chunks = chunk_markdown(write(tmp_path, SAMPLE))

    assert len(chunks) == 2
    assert chunks[0].heading == "1. 时限"
    # Self-describing: the prefix names both the document and the section, so the text still makes
    # sense after it has been pulled out of the file and into a prompt.
    assert chunks[0].text.startswith("示例售后政策 > 1. 时限")
    assert "7 日内可退货" in chunks[0].text


def test_front_matter_is_not_retrievable(tmp_path: Path) -> None:
    """Metadata that reaches the retriever becomes noise that can outrank the policy itself."""
    chunks = chunk_markdown(write(tmp_path, SAMPLE))

    assert all("example.test" not in chunk.text for chunk in chunks)
    assert all("source:" not in chunk.text for chunk in chunks)


def test_a_long_section_is_split_and_every_piece_keeps_the_heading(tmp_path: Path) -> None:
    paragraph = "这是一段很长的政策说明。" * 20  # ~260 chars
    body = "\n\n".join([paragraph] * 5)  # ~1300 chars in one section
    document = f"# 示例\n\n## 超长一节\n\n{body}\n"

    chunks = chunk_markdown(write(tmp_path, document))

    assert len(chunks) >= 3
    assert all(chunk.heading == "超长一节" for chunk in chunks)
    assert all(chunk.text.startswith("示例 > 超长一节") for chunk in chunks)
    # The first part keeps the plain section id; later parts add ".N". Ids stay stable across runs,
    # which is what a citation in an answer needs.
    assert chunks[0].chunk_id == "policy#1"
    assert [chunk.chunk_id for chunk in chunks[1:]] == [
        f"policy#1.{i}" for i in range(2, len(chunks) + 1)
    ]


def test_every_chunk_fits_the_budget(tmp_path: Path) -> None:
    paragraph = "政策条款。" * 60
    document = "# 示例\n\n## 一节\n\n" + "\n\n".join([paragraph] * 4) + "\n"

    chunks = chunk_markdown(write(tmp_path, document))

    assert all(chunk.char_count <= MAX_CHUNK_CHARS for chunk in chunks)
