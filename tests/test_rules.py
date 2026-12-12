"""Unit tests for the rule-based extractors in rules.py."""

from sds_extraction.rules import extract_revision_date


def test_revision_date_ignores_print_date_before_it() -> None:
    text = "Afdrukdatum: 08.07.2026   herzien op: 20.04.2026"
    assert extract_revision_date(text) == ("20/04/2026", "herzien op: 20.04.2026")


def test_revision_date_ignores_issue_and_replaced_version_dates() -> None:
    text = (
        "Datum van uitgave: 22-11-2018 Datum herziening: 21-7-2026 Vervangt versie van: 7-12-2023"
    )
    assert extract_revision_date(text)[0] == "21/07/2026"


def test_revision_date_only_print_date_gives_none() -> None:
    assert extract_revision_date("Afdrukdatum: 08.07.2026") == (None, None)


def test_revision_date_impossible_date_gives_none() -> None:
    assert extract_revision_date("Revision date: 31.02.2026") == (None, None)


def test_revision_date_product_code_is_not_a_date() -> None:
    assert extract_revision_date("Productcode : 98.60.01") == (None, None)


def test_revision_date_label_is_case_insensitive_and_german_works() -> None:
    assert extract_revision_date("HERZIEN OP: 5/3/2026")[0] == "05/03/2026"
    assert extract_revision_date("Überarbeitet am: 01.12.2026")[0] == "01/12/2026"


def test_revision_date_two_digit_year_gives_none() -> None:
    assert extract_revision_date("herzien op: 20.04.26") == (None, None)
