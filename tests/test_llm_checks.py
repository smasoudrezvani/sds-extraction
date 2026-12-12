"""Tests for the pure LLM helpers: prompt building, answer checks, comparison, cost. No network."""

from sds_extraction.llm import build_user_message


def test_user_message_has_three_delimited_parts_in_order() -> None:
    message = build_user_message("herzien op: 20.04.2026", "Handelsnaam: Foo", "H319")
    header_at = message.index("=== DOCUMENT HEADER ===\nherzien op: 20.04.2026")
    name_at = message.index("=== SECTION 1.1 ===\nHandelsnaam: Foo")
    codes_at = message.index("=== SECTION 2.2 ===\nH319")
    assert header_at < name_at < codes_at


def test_user_message_marks_missing_section() -> None:
    message = build_user_message("header", None, "H319")
    assert "=== SECTION 1.1 ===\n(not found)" in message
