"""Evaluation script tests (made-up data) and the end-to-end test on data/input vs eval/gold.json."""

import importlib.util
import json
from pathlib import Path

import pytest

from sds_extraction.pipeline import run

EVALUATE_PATH = Path(__file__).parent.parent / "eval" / "evaluate.py"
_spec = importlib.util.spec_from_file_location("evaluate", EVALUATE_PATH)
evaluate = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(evaluate)

GOLD = [
    {
        "document_id": "doc",
        "trade_name": "FOO",
        "trade_name_alternative": "Foo",
        "revision_date": "20/04/2026",
        "hazard_statements": ["H225", "EUH066"],
    }
]


def record(**changes: object) -> dict:
    base = {
        "document_id": "doc",
        "trade_name": "FOO",
        "trade_name_alternative": "Foo",
        "revision_date": "20/04/2026",
        "hazard_statements": ["H225", "EUH066"],
        "llm": {
            "fields": {
                "trade_name": "Foo",
                "revision_date": "20/04/2026",
                "hazard_codes": ["EUH066", "H225"],
            }
        },
    }
    return {**base, **changes}


def test_compare_field_exact_match_and_order_note() -> None:
    assert evaluate.compare_field("FOO", "FOO") == (True, "")
    assert evaluate.compare_field(None, None) == (True, "")
    assert evaluate.compare_field(["H319", "H225"], ["H225", "H319"]) == (
        False,
        "same codes, different order",
    )
    assert evaluate.compare_field("", None) == (False, "")


def test_llm_value_is_na_without_llm_or_for_alternative() -> None:
    assert evaluate.llm_value(record(llm=None), "trade_name") == "n/a"
    assert evaluate.llm_value(record(), "trade_name_alternative") == "n/a"
    assert evaluate.llm_value(record(), "hazard_statements") == ["EUH066", "H225"]


def test_llm_equals_final_compares_codes_as_sets() -> None:
    assert evaluate.llm_agrees(["H225", "EUH066"], ["EUH066", "H225"]) == "yes"
    assert evaluate.llm_agrees("FOO", "Foo") == "no"
    assert evaluate.llm_agrees("FOO", "n/a") == "n/a"


def test_evaluate_rows_all_match() -> None:
    rows = evaluate.evaluate_rows({"doc": record()}, GOLD)
    assert len(rows) == 4
    assert all(row["match"] for row in rows)


def test_evaluate_rows_missing_record_does_not_match() -> None:
    rows = evaluate.evaluate_rows({}, GOLD)
    assert not any(row["match"] for row in rows)


def test_report_has_score_and_smoke_test_line() -> None:
    report = evaluate.format_report(evaluate.evaluate_rows({"doc": record()}, GOLD))
    assert "4 of 4 fields match." in report
    assert "3 documents = a smoke test, not an accuracy estimate." in report


def write_inputs(tmp_path: Path, gold: list[dict], records: list[dict]) -> list[str]:
    gold_path, records_path = tmp_path / "gold.json", tmp_path / "records.jsonl"
    gold_path.write_text(json.dumps(gold), encoding="utf-8")
    records_path.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
    report = str(tmp_path / "report.md")
    return ["--gold", str(gold_path), "--records", str(records_path), "--report", report]


def test_main_exit_0_on_full_match_and_writes_report(tmp_path: Path) -> None:
    assert evaluate.main(write_inputs(tmp_path, GOLD, [record()])) == 0
    assert "4 of 4 fields match." in (tmp_path / "report.md").read_text(encoding="utf-8")


def test_main_exit_1_on_a_changed_gold_value(tmp_path: Path) -> None:
    gold = [{**GOLD[0], "revision_date": "21/04/2026"}]
    assert evaluate.main(write_inputs(tmp_path, gold, [record()])) == 1


def test_main_exit_2_when_gold_not_filled(tmp_path: Path) -> None:
    gold = [{**GOLD[0], "trade_name": "FILL_ME"}]
    assert evaluate.main(write_inputs(tmp_path, gold, [record()])) == 2


def test_placeholder_check() -> None:
    assert evaluate.has_placeholders([{**GOLD[0], "hazard_statements": "FILL_ME"}])
    assert not evaluate.has_placeholders(GOLD)


REPO_ROOT = Path(__file__).parent.parent
INPUT_DIR = REPO_ROOT / "data" / "input"
GOLD_PATH = REPO_ROOT / "eval" / "gold.json"


def test_end_to_end_pipeline_matches_gold_on_real_pdfs(tmp_path: Path) -> None:
    if not list(INPUT_DIR.glob("*.pdf")):
        pytest.skip(f"no PDFs in {INPUT_DIR}: copy the assignment PDFs there to run this test")
    records, _ = run(INPUT_DIR, tmp_path, None, "end-to-end")

    by_id = {record.document_id: record.model_dump() for record in records}
    gold = json.loads(GOLD_PATH.read_text(encoding="utf-8"))
    mismatches = [row for row in evaluate.evaluate_rows(by_id, gold) if not row["match"]]
    assert mismatches == []
    assert len(records) == len(gold)
