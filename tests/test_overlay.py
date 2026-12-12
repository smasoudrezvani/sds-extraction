"""Tests for overlay detection: text hidden under a white box, with new text painted on top."""

from pathlib import Path

import pymupdf

from sds_extraction.cli import HEADER_LINES
from sds_extraction.pdf_reader import (
    Overlay,
    find_overlays,
    inside_fraction,
    is_white_cover,
    read_pages,
)
from sds_extraction.pipeline import resolve_trade_name
from sds_extraction.rules import extract_hazard_codes, extract_revision_date, extract_trade_name
from sds_extraction.sections import join_pages, page_one_head, slice_section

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


PAGE_ONE_TOP = """Veiligheidsinformatieblad
Afdrukdatum: 08.07.2026
herzien op: 20.04.2026
1.1 Productidentificatie"""
PAGE_ONE_BOTTOM = """1.2 Relevant gebruik
Lijm
2.2 Etiketteringselementen
H225Licht ontvlambare vloeistof en damp.
Pagina 1 van 2"""
PAGE_TWO = """Veiligheidsinformatieblad
(Vervolg van blz. 1)
EUH066 Herhaalde blootstelling kan een droge huid veroorzaken.
P210 Verwijderd houden van warmte.
2.3 Andere gevaren
Geen."""
LINE_HEIGHT = 14
NAME_Y = 140  # baseline of the trade-name line, below the 4 lines of PAGE_ONE_TOP
NAME_COVER = pymupdf.Rect(155, NAME_Y - 12, 400, NAME_Y + 4)


def make_stamped_sds(path: Path) -> None:
    """Write a 2-page SDS: stamped trade name in 1.1, section 2.2 running onto page 2."""
    with pymupdf.open() as document:
        page = document.new_page()
        page.insert_text((72, NAME_Y - 4 * LINE_HEIGHT), PAGE_ONE_TOP)
        page.insert_text((72, NAME_Y), "Handelsnaam:")
        page.insert_text((160, NAME_Y), "Foo Kitchen")
        page.draw_rect(NAME_COVER, color=None, fill=WHITE)
        page.insert_text((160, NAME_Y), "FOO 300ML*12")
        page.insert_text((72, NAME_Y + 2 * LINE_HEIGHT), PAGE_ONE_BOTTOM)
        document.new_page().insert_text((72, 72), PAGE_TWO)
        document.save(path)


def test_pipeline_on_stamped_pdf_keeps_both_names_and_codes_across_page_break(
    tmp_path: Path,
) -> None:
    pdf_path = tmp_path / "stamped_sds.pdf"
    make_stamped_sds(pdf_path)

    pages = read_pages(pdf_path)
    text = join_pages(pages)
    rule_name, _ = extract_trade_name(slice_section(text, "1.1", "1.2") or "")
    trade_name, alternative, warnings = resolve_trade_name(rule_name, find_overlays(pdf_path))
    revision_date, _ = extract_revision_date(page_one_head(pages, HEADER_LINES))
    codes = extract_hazard_codes(slice_section(text, "2.2", "2.3") or "")

    assert len(pages) == 2
    assert rule_name == "Foo Kitchen"
    assert (trade_name, alternative, warnings) == (
        "FOO 300ML*12",
        "Foo Kitchen",
        ["overlay_detected"],
    )
    assert revision_date == "20/04/2026"
    assert codes == ["H225", "EUH066"]
