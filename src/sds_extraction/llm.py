"""Optional LLM second reader (Gemini) and the code checks on its answer."""

import logging
import re
from datetime import date

from sds_extraction.pdf_reader import clean
from sds_extraction.rules import OUTPUT_DATE_FORMAT, extract_hazard_codes
from sds_extraction.schema import LlmFields

logger = logging.getLogger(__name__)

MODEL_ID = "gemini-3.1-flash-lite"
TEMPERATURE = 0.0
MAX_OUTPUT_TOKENS = 1024  # one answer is ~75 tokens; this only stops a runaway answer
TIMEOUT_SECONDS = 60
PROMPT_VERSION = "v1"
# Paid-tier list price for MODEL_ID (standard API, text input/output), Gemini API pricing page,
# noted 2026-12-12. The free tier costs nothing; this estimate is for comparing with rules only.
PRICE_USD_PER_1M_INPUT_TOKENS = 0.25
PRICE_USD_PER_1M_OUTPUT_TOKENS = 1.50  # output includes thinking tokens
TOKENS_PER_MILLION = 1_000_000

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
# Any day-first date with a 4-digit year, with or without a label. example: "21-7-2026"
ANY_DATE = re.compile(r"(?<!\d)(\d{1,2})[./-](\d{1,2})[./-](\d{4})(?!\d)")
REJECTED = "llm_rejected:{field}"  # example: "llm_rejected:trade_name"
DISAGREES = "llm_disagrees:{field}"  # example: "llm_disagrees:revision_date"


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


def dates_in_text(text: str) -> set[str]:
    """Return every real calendar date written in the text, as dd/mm/yyyy."""
    found = set()
    for day, month, year in ANY_DATE.findall(text):
        try:
            found.add(date(int(year), int(month), int(day)).strftime(OUTPUT_DATE_FORMAT))
        except ValueError:
            continue
    return found


def check_llm_fields(
    fields: LlmFields, header: str, section_1_1: str | None, section_2_2: str | None
) -> tuple[LlmFields, list[str]]:
    """Keep only LLM values that the source text confirms; reject the others.

    Args:
        fields: The LLM answer.
        header: First lines of page 1 (where the revision date is).
        section_1_1: Text of subsection 1.1, or None.
        section_2_2: Text of subsection 2.2, or None.

    Returns:
        (checked fields, warnings such as "llm_rejected:trade_name").
    """
    warnings = []
    trade_name = fields.trade_name
    if trade_name is not None and clean(trade_name) not in clean(section_1_1 or ""):
        trade_name = None
        warnings.append(REJECTED.format(field="trade_name"))
    revision_date = fields.revision_date
    if revision_date is not None and revision_date not in dates_in_text(header):
        revision_date = None
        warnings.append(REJECTED.format(field="revision_date"))
    codes_in_source = extract_hazard_codes(section_2_2 or "")
    hazard_codes = [code for code in fields.hazard_codes if code in codes_in_source]
    if len(hazard_codes) < len(fields.hazard_codes):
        warnings.append(REJECTED.format(field="hazard_codes"))
    return LlmFields(
        trade_name=trade_name, revision_date=revision_date, hazard_codes=hazard_codes
    ), warnings


def compare(rule_fields: LlmFields, llm_fields: LlmFields) -> dict[str, bool]:
    """Say per field whether the rules and the LLM agree.

    Names are compared with whitespace normalised, codes as sets (order does not matter).

    Args:
        rule_fields: Values found by the rules (trade name before overlay resolution).
        llm_fields: Checked LLM values.

    Returns:
        Field name -> True if both agree (also when both found nothing).
    """
    rule_name, llm_name = rule_fields.trade_name, llm_fields.trade_name
    return {
        "trade_name": (clean(rule_name) if rule_name else None)
        == (clean(llm_name) if llm_name else None),
        "revision_date": rule_fields.revision_date == llm_fields.revision_date,
        "hazard_codes": set(rule_fields.hazard_codes) == set(llm_fields.hazard_codes),
    }


def disagreements(agrees: dict[str, bool]) -> list[str]:
    """Turn the comparison into warnings, e.g. ["llm_disagrees:revision_date"]."""
    return [DISAGREES.format(field=field) for field, same in agrees.items() if not same]


def estimate_cost_usd(input_tokens: int, output_tokens: int) -> float:
    """Estimate the paid-tier price of LLM calls from their token counts.

    Args:
        input_tokens: Prompt tokens sent.
        output_tokens: Tokens produced, thinking tokens included.

    Returns:
        Estimated cost in US dollars.
    """
    return (
        input_tokens * PRICE_USD_PER_1M_INPUT_TOKENS
        + output_tokens * PRICE_USD_PER_1M_OUTPUT_TOKENS
    ) / TOKENS_PER_MILLION
