"""Optional LLM second reader (Gemini) and the code checks on its answer."""

import logging

logger = logging.getLogger(__name__)

MODEL_ID = "gemini-3.1-flash-lite"
TEMPERATURE = 0.0
MAX_OUTPUT_TOKENS = 1024  # one answer is ~75 tokens; this only stops a runaway answer
TIMEOUT_SECONDS = 60
PROMPT_VERSION = "v1"

SYSTEM_PROMPT = (
    "You extract fields from an EU Safety Data Sheet. Use only the text you are given.\n"
    "- trade_name: the value after the trade-name label in section 1.1, copied exactly, in its "
    "original language. No UFI, no product codes.\n"
    "- revision_date: the date labelled as the revision date. Not the print date, not the issue "
    "date, not the date of the version it replaces. Output it as dd/mm/yyyy.\n"
    "- hazard_codes: the H and EUH codes that appear in the section 2.2 text only. No P-codes.\n"
    "If a field is not in the text, return null (an empty list for hazard_codes). Never guess."
)
MISSING_SECTION = "(not found)"  # sent instead of a section the rules could not cut out
# example: "=== SECTION 2.2 ===\nH225 Licht ontvlambaar ..."
USER_TEMPLATE = (
    "=== DOCUMENT HEADER ===\n{header}\n\n"
    "=== SECTION 1.1 ===\n{section_1_1}\n\n"
    "=== SECTION 2.2 ===\n{section_2_2}\n"
)


def build_user_message(header: str, section_1_1: str | None, section_2_2: str | None) -> str:
    """Fill the user message with the three source texts; a missing section is marked as such.

    Args:
        header: First lines of page 1 (where the revision date is).
        section_1_1: Text of subsection 1.1, or None if not found.
        section_2_2: Text of subsection 2.2, or None if not found.

    Returns:
        The user message for the LLM.
    """
    return USER_TEMPLATE.format(
        header=header,
        section_1_1=section_1_1 if section_1_1 is not None else MISSING_SECTION,
        section_2_2=section_2_2 if section_2_2 is not None else MISSING_SECTION,
    )
