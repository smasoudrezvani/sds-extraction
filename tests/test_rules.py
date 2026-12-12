"""Unit tests for the rule-based extractors in rules.py."""

from sds_extraction.rules import (
    code_lines,
    extract_hazard_codes,
    extract_revision_date,
    extract_trade_name,
    format_codes,
)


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


def test_hazard_codes_glued_to_next_word() -> None:
    text = "H225Licht ontvlambare ... H319Veroorzaakt ... EUH066Herhaalde"
    assert extract_hazard_codes(text) == ["H225", "H319", "EUH066"]


def test_hazard_codes_never_return_p_codes() -> None:
    text = "H224 - Zeer licht ontvlambaar P210 - Verwijderd houden P301+P310+P331"
    assert extract_hazard_codes(text) == ["H224"]


def test_hazard_codes_keep_suffix_and_exact_case() -> None:
    assert extract_hazard_codes("H360FD H361f H360Fd H361fd H350i") == [
        "H360FD",
        "H361f",
        "H360Fd",
        "H361fd",
        "H350i",
    ]


def test_hazard_codes_suffix_followed_by_lowercase_is_a_word() -> None:
    assert extract_hazard_codes("H360Dit kan de vruchtbaarheid schaden") == ["H360"]


def test_hazard_codes_suffix_only_for_its_own_codes() -> None:
    assert extract_hazard_codes("H225F H350D") == ["H225", "H350"]


def test_hazard_codes_euh_has_no_a_suffix() -> None:
    assert extract_hazard_codes("EUH208A Bevat") == ["EUH208"]


def test_hazard_codes_combined_codes_are_split() -> None:
    assert extract_hazard_codes("H300+H310 Dodelijk") == ["H300", "H310"]


def test_hazard_codes_not_inside_other_words_or_numbers() -> None:
    assert extract_hazard_codes("ABH225 1H319 H2250") == []


def test_hazard_codes_none_in_section_gives_empty_list() -> None:
    assert extract_hazard_codes("Gevarenaanduidingen Niet van toepassing") == []


def test_hazard_codes_duplicates_removed_order_kept() -> None:
    assert extract_hazard_codes("H319 H225 H319 EUH066 H225") == ["H319", "H225", "EUH066"]


def test_format_codes_joins_with_comma_space() -> None:
    assert format_codes(["H225", "H319", "EUH066"]) == "H225, H319, EUH066"


def test_format_codes_empty_list_gives_empty_text() -> None:
    assert format_codes([]) == ""


def test_trade_name_after_label_on_same_line() -> None:
    assert extract_trade_name("1.1 Productidentificatie\nHandelsnaam: Foo Bar 2T") == (
        "Foo Bar 2T",
        "Handelsnaam: Foo Bar 2T",
    )


def test_trade_name_value_in_next_table_cell() -> None:
    text = "Handelsnaam\n: Foo Bar 2T\nUFI\n: F880-50PP-P00D-6M85"
    assert extract_trade_name(text)[0] == "Foo Bar 2T"


def test_trade_name_english_label() -> None:
    assert extract_trade_name("Trade name : Foo")[0] == "Foo"


def test_trade_name_label_is_case_insensitive() -> None:
    assert extract_trade_name("HANDELSNAAM: Foo")[0] == "Foo"


def test_trade_name_without_label_gives_none() -> None:
    assert extract_trade_name("1.1 Productidentificatie\nFoo Bar") == (None, None)


def test_trade_name_without_letters_gives_none() -> None:
    assert extract_trade_name("Handelsnaam: 98.60.01") == (None, None)


def test_trade_name_ufi_is_not_a_name() -> None:
    assert extract_trade_name("Handelsnaam: F880-50PP-P00D-6M85") == (None, None)


def test_trade_name_empty_value_gives_none() -> None:
    assert extract_trade_name("Handelsnaam:   ") == (None, None)


def test_trade_name_only_one_line_break_allowed() -> None:
    assert extract_trade_name("Handelsnaam\n\nFoo") == (None, None)


def test_code_lines_keep_lines_with_codes_including_glued_ones() -> None:
    section = "2.2 Etiketteringselementen\nH225Licht ontvlambaar\nP210 Verwijderd houden\nEUH066 Droge huid"
    assert code_lines(section) == "H225Licht ontvlambaar\nEUH066 Droge huid"


def test_code_lines_drop_p_code_only_line() -> None:
    assert code_lines("P210 Verwijderd houden") == ""


def test_code_lines_without_codes_is_empty() -> None:
    assert code_lines("2.2 Etiketteringselementen\nNiet van toepassing") == ""
