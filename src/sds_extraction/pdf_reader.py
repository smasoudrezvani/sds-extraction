"""Read text and paint-order information from PDF pages with PyMuPDF."""

import logging
from pathlib import Path

import pymupdf

logger = logging.getLogger(__name__)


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
