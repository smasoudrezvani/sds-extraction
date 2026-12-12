"""Tests for overlay detection: text hidden under a white box, with new text painted on top."""

from pathlib import Path

import pymupdf

from sds_extraction.pdf_reader import (
    Overlay,
    find_overlays,
    inside_fraction,
    is_white_cover,
)

WHITE = (1, 1, 1)
LABEL_POINT = (72, 100)
NAME_POINT = (160, 100)
COVER = pymupdf.Rect(155, 85, 400, 105)


def make_stamped_pdf(path: Path, hidden: str, visible: str | None) -> None:
    """Write a 1-page PDF: label + hidden name, then a white box over the name, then visible text."""
    with pymupdf.open() as document:
        page = document.new_page()
        page.insert_text(LABEL_POINT, "Handelsnaam:")
        page.insert_text(NAME_POINT, hidden)
        page.draw_rect(COVER, color=None, fill=WHITE)
        if visible is not None:
            page.insert_text(NAME_POINT, visible)
        document.save(path)


def test_find_overlays_returns_hidden_and_visible_text(tmp_path: Path) -> None:
    pdf_path = tmp_path / "stamped.pdf"
    make_stamped_pdf(pdf_path, "Foo Kitchen", "FOO 300ML*12")
    assert find_overlays(pdf_path) == [Overlay("Foo Kitchen", "FOO 300ML*12", 0)]


def test_find_overlays_label_outside_box_is_not_hidden(tmp_path: Path) -> None:
    pdf_path = tmp_path / "stamped.pdf"
    make_stamped_pdf(pdf_path, "Foo Kitchen", "FOO 300ML*12")
    assert "Handelsnaam" not in find_overlays(pdf_path)[0].hidden_text


def test_find_overlays_cover_without_text_on_top_has_empty_visible(tmp_path: Path) -> None:
    pdf_path = tmp_path / "erased.pdf"
    make_stamped_pdf(pdf_path, "Foo Kitchen", None)
    assert find_overlays(pdf_path) == [Overlay("Foo Kitchen", "", 0)]


def test_find_overlays_plain_pdf_has_none(tmp_path: Path) -> None:
    pdf_path = tmp_path / "plain.pdf"
    with pymupdf.open() as document:
        document.new_page().insert_text(LABEL_POINT, "Handelsnaam: Foo")
        document.save(pdf_path)
    assert find_overlays(pdf_path) == []


def test_find_overlays_white_box_painted_before_text_is_not_a_cover(tmp_path: Path) -> None:
    pdf_path = tmp_path / "background.pdf"
    with pymupdf.open() as document:
        page = document.new_page()
        page.draw_rect(COVER, color=None, fill=WHITE)
        page.insert_text(NAME_POINT, "Foo Kitchen")
        document.save(pdf_path)
    assert find_overlays(pdf_path) == []


def test_is_white_cover_needs_white_opaque_fill() -> None:
    drawing = {"type": "f", "fill": (1.0, 1.0, 1.0), "fill_opacity": 1.0}
    assert is_white_cover(drawing)
    assert not is_white_cover({**drawing, "fill": (0.9, 0.9, 0.9)})
    assert not is_white_cover({**drawing, "fill_opacity": 0.5})
    assert not is_white_cover({**drawing, "type": "s", "fill": None})


def test_inside_fraction_half_inside() -> None:
    box = pymupdf.Rect(0, 0, 10, 10)
    assert inside_fraction(box, pymupdf.Rect(5, 0, 20, 10)) == 0.5
    assert inside_fraction(pymupdf.Rect(0, 0, 0, 0), box) == 0.0
