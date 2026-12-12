"""Read text and paint-order information from PDF pages with PyMuPDF."""

import logging
from dataclasses import dataclass
from pathlib import Path

import pymupdf

logger = logging.getLogger(__name__)

WHITE = (1.0, 1.0, 1.0)  # RGB fill of a cover box, example: drawing["fill"] == (1.0, 1.0, 1.0)
FULLY_OPAQUE = 1.0  # fill_opacity of a cover that hides what is under it
FILL_TYPE = "f"  # drawing type "f" (fill) or "fs" (fill + stroke) is filled
# A character counts as hidden if at least this share of its box lies under the cover.
# example: 0.5 = "mostly inside"
MIN_INSIDE_FRACTION = 0.5


def read_pages(path: Path) -> list[str]:
    """Return the plain text of every page, in page order.

    Uses `page.get_text()` without sorting, so text comes in the order it is stored in the PDF.

    Args:
        path: The PDF file.

    Returns:
        One string per page.
    """
    with pymupdf.open(path) as document:
        pages = [page.get_text() for page in document]
    logger.debug("doc=%s step=read pages=%d", path.stem, len(pages))
    for number, text in enumerate(pages, start=1):
        logger.debug("doc=%s step=read page=%d chars=%d", path.stem, number, len(text))
    return pages


@dataclass(frozen=True)
class Overlay:
    """Text covered by a white box (hidden) and the text painted on top of the box (visible)."""

    hidden_text: str
    visible_text: str
    page_number: int


def is_white_cover(drawing: dict) -> bool:
    """True if a drawing is a filled, fully opaque, white shape (a possible cover)."""
    return (
        FILL_TYPE in drawing["type"]
        and drawing["fill"] == WHITE
        and drawing["fill_opacity"] == FULLY_OPAQUE
    )


def inside_fraction(box: pymupdf.Rect, cover: pymupdf.Rect) -> float:
    """Share of a box's area that lies inside the cover (0.0 if the box has no area)."""
    if box.is_empty:
        return 0.0
    return (box & cover).get_area() / box.get_area()


def span_text(span: dict) -> str:
    """Full text of one text span from get_texttrace()."""
    return "".join(chr(char[0]) for char in span["chars"])


def clean(text: str) -> str:
    """Collapse runs of whitespace into one space and strip the ends."""
    return " ".join(text.split())


def overlay_for_cover(spans: list[dict], cover: dict, page_number: int) -> Overlay:
    """Collect the hidden text under one cover and the visible text painted on top of it."""
    rect = pymupdf.Rect(cover["rect"])
    hidden = "".join(
        chr(char[0])
        for span in spans
        if span["seqno"] < cover["seqno"]
        for char in span["chars"]
        if inside_fraction(pymupdf.Rect(char[3]), rect) >= MIN_INSIDE_FRACTION
    )
    visible = " ".join(
        span_text(span)
        for span in spans
        if span["seqno"] > cover["seqno"] and pymupdf.Rect(span["bbox"]).intersects(rect)
    )
    return Overlay(clean(hidden), clean(visible), page_number)


def find_overlays(path: Path, page_number: int = 0) -> list[Overlay]:
    """Find white boxes that cover earlier text on one page (a stamped PDF).

    Paint order (seqno): smaller = painted earlier = underneath.

    Args:
        path: The PDF file.
        page_number: Zero-based page index; the trade name is on the first page.

    Returns:
        One Overlay per white cover that has hidden text under it.
    """
    with pymupdf.open(path) as document:
        page = document[page_number]
        spans = sorted(page.get_texttrace(), key=lambda span: span["seqno"])
        covers = [drawing for drawing in page.get_drawings() if is_white_cover(drawing)]
    overlays = [overlay_for_cover(spans, cover, page_number) for cover in covers]
    found = [overlay for overlay in overlays if overlay.hidden_text]
    for overlay in found:
        logger.debug(
            "doc=%s step=overlay hidden=%r visible=%r",
            path.stem,
            overlay.hidden_text,
            overlay.visible_text,
        )
    return found
