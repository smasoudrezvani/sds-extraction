"""Tests for reading PDF pages and slicing SDS subsections."""

from pathlib import Path

import pymupdf

from sds_extraction.pdf_reader import read_pages


def test_read_pages_returns_one_text_per_page(tmp_path: Path) -> None:
    pdf_path = tmp_path / "two_pages.pdf"
    with pymupdf.open() as document:
        for text in ("Page one text", "Page two text"):
            page = document.new_page()
            page.insert_text((72, 72), text)
        document.save(pdf_path)

    pages = read_pages(pdf_path)

    assert len(pages) == 2
    assert "Page one text" in pages[0]
    assert "Page two text" in pages[1]
