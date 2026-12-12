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
