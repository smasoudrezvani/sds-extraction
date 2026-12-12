"""Tests for reading PDF pages and slicing SDS subsections."""

from pathlib import Path

import pymupdf

from sds_extraction.pdf_reader import read_pages
from sds_extraction.sections import (
    heading_number,
    join_pages,
    page_one_head,
    slice_section,
)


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


def test_join_pages_keeps_next_page_heading_on_its_own_line() -> None:
    text = join_pages(["H225 Licht ontvlambaar", "2.3 Andere gevaren"])
    assert text.splitlines() == ["H225 Licht ontvlambaar", "2.3 Andere gevaren"]


PAGE_BREAK_DOC = """RUBRIEK 2: Identificatie van de gevaren
· 2.1 Indeling van de stof of het mengsel
Flam. Liq. 2
· 2.2 Etiketteringselementen
H225 Licht ontvlambare vloeistof en damp.
Pagina 1 van 13
Printdatum 08.07.2026
Veiligheidsinformatieblad
(Vervolg van blz. 1)
EUH066 Herhaalde blootstelling kan een droge huid veroorzaken.
· 2.3 Andere gevaren
Geen.
RUBRIEK 3: Samenstelling"""


def test_heading_number_accepts_bullet_and_trailing_dot() -> None:
    assert heading_number("· 2.2 Etiketteringselementen") == "2.2"
    assert heading_number("2.2. Etiketteringselementen") == "2.2"
    assert heading_number("2.2.1 Iets") == "2.2.1"
    assert heading_number("Zie 2.2 hierboven") is None


def test_slice_section_with_bullet_heading() -> None:
    result = slice_section(PAGE_BREAK_DOC, "2.2", "2.3")
    assert result is not None
    assert result.splitlines()[0] == "· 2.2 Etiketteringselementen"
    assert "2.3" not in result


def test_slice_section_with_trailing_dot_heading() -> None:
    text = "2.2. Etiketteringselementen\nH224 Zeer licht ontvlambaar\n2.3. Andere gevaren"
    assert (
        slice_section(text, "2.2", "2.3")
        == "2.2. Etiketteringselementen\nH224 Zeer licht ontvlambaar"
    )


def test_slice_section_continues_over_page_break() -> None:
    result = slice_section(PAGE_BREAK_DOC, "2.2", "2.3")
    assert result is not None
    assert "H225" in result
    assert "(Vervolg van blz. 1)" in result
    assert "EUH066" in result


def test_slice_section_ignores_number_in_middle_of_line() -> None:
    text = "Zie rubriek 2.2 voor details\nGeen etiket\n2.3 Andere gevaren"
    assert slice_section(text, "2.2", "2.3") is None


def test_slice_section_ignores_deeper_subsection_number() -> None:
    text = "2.2.1 Iets anders\n2.2 Etiketteringselementen\nH319\n2.3 Andere gevaren"
    assert slice_section(text, "2.2", "2.3") == "2.2 Etiketteringselementen\nH319"


def test_slice_section_missing_start_returns_none() -> None:
    assert slice_section(PAGE_BREAK_DOC, "1.1", "1.2") is None


def test_slice_section_missing_end_falls_back_to_next_rubriek() -> None:
    text = (
        "2.2 Etiketteringselementen\nH336 Kan slaperigheid veroorzaken.\nRUBRIEK 3: Samenstelling"
    )
    assert (
        slice_section(text, "2.2", "2.3")
        == "2.2 Etiketteringselementen\nH336 Kan slaperigheid veroorzaken."
    )


def test_slice_section_without_any_end_returns_none() -> None:
    assert slice_section("2.2 Etiketteringselementen\nH336", "2.2", "2.3") is None


def test_page_one_head_keeps_only_first_lines_of_page_one() -> None:
    pages = ["Titel\nAfdrukdatum: 08.07.2026\nherzien op: 20.04.2026\nRUBRIEK 1", "Pagina 2"]
    assert page_one_head(pages, 3) == "Titel\nAfdrukdatum: 08.07.2026\nherzien op: 20.04.2026"


def test_page_one_head_without_pages_is_empty() -> None:
    assert page_one_head([], 3) == ""
