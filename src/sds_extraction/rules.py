"""Rule-based extractors: pure functions from text to field values."""

import re
from datetime import date

# Labels that introduce the REVISION date (never print, issue or "replaces version" dates).
# example: "herzien op: 20.04.2026"
REVISION_LABELS = (
    "Datum van herziening",
    "Datum herziening",
    "Herzieningsdatum",
    "Date of revision",
    "Überarbeitet am",
    "Revisiedatum",
    "Revision date",
    "herzien op",
)
MAX_LABEL_DATE_GAP = 5  # characters of ":" or spaces between label and date, example: " : "
# Label, short gap, then day-first date with a 4-digit year. example: "Datum herziening: 21-7-2026"
REVISION_DATE = re.compile(
    rf"(?:{'|'.join(re.escape(label) for label in REVISION_LABELS)})"
    rf"[\s:]{{0,{MAX_LABEL_DATE_GAP}}}"
    r"(\d{1,2})[./-](\d{1,2})[./-](\d{4})(?!\d)",
    re.IGNORECASE,
)
OUTPUT_DATE_FORMAT = "%d/%m/%Y"  # example: 20/04/2026

# H or EUH + exactly 3 digits, no letter/digit directly before, no digit directly after; optional
# suffix not followed by a lowercase letter. No word boundary after the code: PDFs may glue it to
# the next word.
# example: "H225Licht" -> H225, "H361fd" -> H361fd, "H360Dit" -> H360, "H2250" / "P210" -> no match
HAZARD_CODE = re.compile(
    r"(?<![A-Za-z0-9])(EUH\d{3}|H\d{3})(?!\d)(?:(FD|Fd|Df|fd|F|D|f|d|i)(?![a-z]))?"
)
# Which codes may carry which suffix. example: "H350i" keeps "i", "H225F" -> H225
FERTILITY_SUFFIXES = ("FD", "Fd", "Df", "fd", "F", "D", "f", "d")
ALLOWED_SUFFIXES = {"H360": FERTILITY_SUFFIXES, "H361": FERTILITY_SUFFIXES, "H350": ("i",)}
CODE_SEPARATOR = ", "  # example: "H225, H319, EUH066"

# Labels that introduce the trade name in section 1.1, longest first.
# example: "Handelsnaam: Foo Bar 2T"
TRADE_NAME_LABELS = (
    "Handelsnaam/benaming",
    "Nom commercial",
    "Product name",
    "Handelsnaam",
    "Handelsname",
    "Productnaam",
    "Trade name",
)
# Label, then spaces/colons with at most ONE line break (table layout), then the rest of that line.
# example: "Handelsnaam\n: Foo Bar 2T" -> "Foo Bar 2T"
TRADE_NAME = re.compile(
    rf"(?:{'|'.join(re.escape(label) for label in TRADE_NAME_LABELS)})[ \t:]*\n?[ \t:]*([^\n]*)",
    re.IGNORECASE,
)
# Unique Formula Identifier: 4 blocks of 4 characters. example: "F880-50PP-P00D-6M85"
UFI = re.compile(r"[A-Z0-9]{4}(?:-[A-Z0-9]{4}){3}")


def extract_revision_date(text: str) -> tuple[str | None, str | None]:
    """Find the date that follows a revision label and return it as dd/mm/yyyy.

    Only the first labelled date counts. There is no fallback to other dates.

    Args:
        text: Text to search, normally the page-1 header.

    Returns:
        (date as dd/mm/yyyy, matched source text), or (None, None) if there is no labelled date
        or the date does not exist in the calendar.
    """
    match = REVISION_DATE.search(text)
    if match is None:
        return None, None
    day, month, year = (int(part) for part in match.groups())
    try:
        value = date(year, month, day)
    except ValueError:
        return None, None
    return value.strftime(OUTPUT_DATE_FORMAT), match.group(0)


def extract_hazard_codes(section_2_2: str) -> list[str]:
    """Return the H and EUH codes in the section 2.2 text, in document order, without duplicates.

    P-codes are never returned. Case is kept exactly ("H360Fd" stays "H360Fd").

    Args:
        section_2_2: Text of subsection 2.2 (label elements).

    Returns:
        The codes; an empty list if there are none.
    """
    codes: list[str] = []
    for match in HAZARD_CODE.finditer(section_2_2):
        base, suffix = match.group(1), match.group(2)
        code = base + suffix if suffix in ALLOWED_SUFFIXES.get(base, ()) else base
        if code not in codes:
            codes.append(code)
    return codes


def code_lines(section_2_2: str) -> str:
    """Return only the lines of the 2.2 text that contain an H or EUH code (same HAZARD_CODE pattern).

    Used as evidence for the extracted codes; "" if no line has a code.
    """
    return "\n".join(line for line in section_2_2.splitlines() if HAZARD_CODE.search(line))


def format_codes(codes: list[str]) -> str:
    """Join codes into one readable text, e.g. "H225, H319, EUH066"; "" for no codes."""
    return CODE_SEPARATOR.join(codes)


def extract_trade_name(section_1_1: str) -> tuple[str | None, str | None]:
    """Find the value after the first trade-name label in section 1.1.

    The value is the rest of the line, stripped; it is not changed in any other way.

    Args:
        section_1_1: Text of subsection 1.1 (product identifier).

    Returns:
        (trade name, matched source text), or (None, None) if there is no label or the value is
        empty, a UFI, or has no letters.
    """
    match = TRADE_NAME.search(section_1_1)
    if match is None:
        return None, None
    value = match.group(1).strip()
    if not value or UFI.fullmatch(value) or not any(char.isalpha() for char in value):
        return None, None
    return value, match.group(0)
