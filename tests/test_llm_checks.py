"""Tests for the pure LLM helpers: prompt building, answer checks, comparison, cost. No network."""

import pytest
from google.genai import types

from sds_extraction.llm import (
    build_user_message,
    check_llm_fields,
    compare,
    dates_in_text,
    disagreements,
    estimate_cost_usd,
    llm_config,
    token_counts,
)
from sds_extraction.schema import LlmFields


def test_user_message_has_three_delimited_parts_in_order() -> None:
    message = build_user_message("herzien op: 20.04.2026", "Handelsnaam: Foo", "H319")
    header_at = message.index("=== DOCUMENT HEADER ===\nherzien op: 20.04.2026")
    name_at = message.index("=== SECTION 1.1 ===\nHandelsnaam: Foo")
    codes_at = message.index("=== SECTION 2.2 ===\nH319")
    assert header_at < name_at < codes_at


def test_user_message_marks_missing_section() -> None:
    message = build_user_message("header", None, "H319")
    assert "=== SECTION 1.1 ===\n(not found)" in message


HEADER = "Afdrukdatum: 08.07.2026\nherzien op: 20.04.2026"
SECTION_1_1 = "1.1 Productidentificatie\nHandelsnaam: Foo  Bar 2T"
SECTION_2_2 = "2.2 Etiketteringselementen\nH225Licht ontvlambaar\nEUH066 Herhaalde\nP210 Verwijderd"


def answer(trade_name: str | None, revision_date: str | None, codes: list[str]) -> LlmFields:
    return LlmFields(trade_name=trade_name, revision_date=revision_date, hazard_codes=codes)


def test_check_keeps_values_confirmed_by_source() -> None:
    fields = answer("Foo Bar 2T", "20/04/2026", ["H225", "EUH066"])
    assert check_llm_fields(fields, HEADER, SECTION_1_1, SECTION_2_2) == (fields, [])


def test_check_rejects_name_not_in_section_1_1() -> None:
    checked, warnings = check_llm_fields(answer("Foo Kitchen", None, []), HEADER, SECTION_1_1, "")
    assert checked.trade_name is None
    assert warnings == ["llm_rejected:trade_name"]


def test_check_rejects_name_when_section_1_1_missing() -> None:
    checked, warnings = check_llm_fields(answer("Foo", None, []), HEADER, None, "")
    assert checked.trade_name is None
    assert warnings == ["llm_rejected:trade_name"]


def test_check_drops_code_not_in_section_2_2() -> None:
    fields = answer(None, None, ["H225", "H319", "P210"])
    checked, warnings = check_llm_fields(fields, HEADER, SECTION_1_1, SECTION_2_2)
    assert checked.hazard_codes == ["H225"]
    assert warnings == ["llm_rejected:hazard_codes"]


def test_check_drops_h_code_that_is_only_part_of_euh_code() -> None:
    checked, _ = check_llm_fields(answer(None, None, ["H066"]), HEADER, SECTION_1_1, SECTION_2_2)
    assert checked.hazard_codes == []


def test_check_rejects_iso_date() -> None:
    checked, warnings = check_llm_fields(answer(None, "2026-04-20", []), HEADER, SECTION_1_1, "")
    assert checked.revision_date is None
    assert warnings == ["llm_rejected:revision_date"]


def test_check_rejects_date_not_in_header() -> None:
    checked, _ = check_llm_fields(answer(None, "21/04/2026", []), HEADER, SECTION_1_1, "")
    assert checked.revision_date is None


def test_check_accepts_print_date_because_it_is_in_the_header() -> None:
    checked, warnings = check_llm_fields(answer(None, "08/07/2026", []), HEADER, SECTION_1_1, "")
    assert checked.revision_date == "08/07/2026"
    assert warnings == []


def test_dates_in_text_normalises_and_skips_impossible_dates() -> None:
    assert dates_in_text("21-7-2026 and 31.02.2026 and 5/3/2026") == {"21/07/2026", "05/03/2026"}


def test_compare_same_codes_in_other_order_agree() -> None:
    rules = answer("Foo", "20/04/2026", ["H225", "EUH066"])
    llm = answer("Foo", "20/04/2026", ["EUH066", "H225"])
    assert compare(rules, llm) == {"trade_name": True, "revision_date": True, "hazard_codes": True}


def test_compare_names_differing_only_in_whitespace_agree() -> None:
    assert compare(answer("Foo  Bar", None, []), answer("Foo Bar ", None, []))["trade_name"]


def test_compare_different_date_disagrees() -> None:
    agrees = compare(answer(None, "20/04/2026", []), answer(None, "08/07/2026", []))
    assert agrees["revision_date"] is False


def test_compare_both_found_nothing_agree() -> None:
    assert compare(answer(None, None, []), answer(None, None, [])) == {
        "trade_name": True,
        "revision_date": True,
        "hazard_codes": True,
    }


def test_compare_rule_found_no_name_but_llm_did_disagrees() -> None:
    assert compare(answer(None, None, []), answer("Foo", None, []))["trade_name"] is False


def test_disagreements_names_each_field_that_differs() -> None:
    agrees = {"trade_name": True, "revision_date": False, "hazard_codes": False}
    assert disagreements(agrees) == ["llm_disagrees:revision_date", "llm_disagrees:hazard_codes"]


def test_cost_of_one_million_tokens_each_is_the_list_price() -> None:
    assert estimate_cost_usd(1_000_000, 0) == pytest.approx(0.25)
    assert estimate_cost_usd(0, 1_000_000) == pytest.approx(1.50)


def test_cost_of_one_small_call() -> None:
    # 289 input + 73 output tokens, the size of one preflight call
    assert estimate_cost_usd(289, 73) == pytest.approx(0.00018175)


def test_cost_of_no_calls_is_zero() -> None:
    assert estimate_cost_usd(0, 0) == 0.0


def test_token_counts_add_thinking_tokens_to_output() -> None:
    usage = types.GenerateContentResponseUsageMetadata(
        prompt_token_count=289, candidates_token_count=73, thoughts_token_count=200
    )
    assert token_counts(usage) == (289, 273)


def test_token_counts_without_thinking_or_usage() -> None:
    usage = types.GenerateContentResponseUsageMetadata(
        prompt_token_count=289, candidates_token_count=73
    )
    assert token_counts(usage) == (289, 73)
    assert token_counts(None) == (0, 0)


def test_llm_config_is_deterministic_json_with_timeout() -> None:
    config = llm_config()
    assert config.temperature == 0.0
    assert config.response_mime_type == "application/json"
    assert config.response_schema is LlmFields
    assert config.http_options.timeout == 60_000
