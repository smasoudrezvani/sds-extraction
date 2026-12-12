"""Join page texts and cut out numbered SDS subsections (1.1, 2.2)."""

import logging
import re

logger = logging.getLogger(__name__)

# A page that ends without a newline must not glue onto the next page's first line.
PAGE_SEPARATOR = "\n"

# Subsection number at the start of a line, after optional bullets/dots/stars/spaces.
# example: "· 2.2 Etiketteringselementen" or "2.2. Etiketteringselementen" -> "2.2"
HEADING_NUMBER = re.compile(r"^[\s·•*.]*(\d+(?:\.\d+)+)\.?(?:\s|$)")

# Main section heading, used as the end of a slice when the next subsection is missing.
# example: "RUBRIEK 3: Samenstelling en informatie over de bestanddelen"
SECTION_HEADING = re.compile(r"^[\s·•*.]*(?:RUBRIEK|SECTION|ABSCHNITT)\s*\d+")


def join_pages(pages: list[str]) -> str:
    """Join all page texts into one text, so a section can run across a page break.

    Args:
        pages: Text of each page, in page order.

    Returns:
        The whole document text.
    """
    return PAGE_SEPARATOR.join(pages)


def heading_number(line: str) -> str | None:
    """Return the subsection number a line starts with ("2.2"), or None."""
    match = HEADING_NUMBER.match(line)
    return match.group(1) if match else None


def slice_section(text: str, start: str, end: str) -> str | None:
    """Cut out a subsection: from the line starting with `start` up to the line starting with `end`.

    If no `end` line follows, the slice ends at the next RUBRIEK/SECTION/ABSCHNITT heading.

    Args:
        text: Whole document text.
        start: Subsection number that opens the slice, e.g. "2.2".
        end: Subsection number that closes the slice (not included), e.g. "2.3".

    Returns:
        The slice, or None if the start line or any end line is missing.
    """
    lines = text.splitlines()
    starts = [i for i, line in enumerate(lines) if heading_number(line) == start]
    if not starts:
        return None
    first = starts[0]
    later = list(enumerate(lines))[first + 1 :]
    ends = [i for i, line in later if heading_number(line) == end]
    if not ends:
        ends = [i for i, line in later if SECTION_HEADING.match(line)]
    if not ends:
        logger.warning("step=slice section=%s no end line (%s or section heading)", start, end)
        return None
    return "\n".join(lines[first : ends[0]])
