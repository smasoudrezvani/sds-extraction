"""Tests for the record schema and the pipeline (status logic, per-document failure)."""

import json
import logging
import re
from datetime import UTC, datetime
from pathlib import Path

import pymupdf
import pytest
from pydantic import ValidationError

from sds_extraction.cli import format_summary, main, make_run_id, parse_args
from sds_extraction.logging_setup import setup_logging
from sds_extraction.pdf_reader import Overlay
from sds_extraction.pipeline import (
    build_evidence,
    build_manifest,
    decide_status,
    failed_record,
    git_commit,
    list_pdfs,
    llm_second_reader,
    llm_settings,
    llm_summary,
    matching_overlay,
    process_document,
    resolve_trade_name,
    run,
    section_warnings,
    status_counts,
    use_llm_name,
    value_warnings,
    write_records,
)
from sds_extraction.schema import LlmCheck, LlmFields, SdsRecord


def test_setup_logging_writes_debug_to_utf8_file(tmp_path: Path) -> None:
    log_path = setup_logging("test-run", tmp_path / "logs")
    logging.getLogger("probe").debug("vlampunt ≥ 23 °C, België")
    logging.shutdown()
    assert log_path.name == "run_test-run.log"
    assert "vlampunt ≥ 23 °C, België" in log_path.read_text(encoding="utf-8")


def test_setup_logging_twice_does_not_duplicate_lines(tmp_path: Path) -> None:
    setup_logging("first", tmp_path)
    log_path = setup_logging("second", tmp_path)
    logging.getLogger("probe").info("one line")
    logging.shutdown()
    assert log_path.read_text(encoding="utf-8").count("one line") == 1


def test_record_rejects_unknown_status() -> None:
    with pytest.raises(ValidationError):
        SdsRecord(
            document_id="doc",
            source_file="doc.pdf",
            trade_name=None,
            trade_name_alternative=None,
            revision_date=None,
            hazard_statements=None,
            hazard_statements_text=None,
            status="done",
            run_id="run",
            pipeline_version="0.1.0",
        )


def test_run_id_is_utc_timestamp_plus_six_hex() -> None:
    assert re.fullmatch(r"\d{8}T\d{6}Z-[0-9a-f]{6}", make_run_id())


def test_parse_args_defaults() -> None:
    args = parse_args([])
    assert args.input_dir == Path("data/input")
    assert args.output_dir == Path("output")
    assert args.llm == "none"


def test_parse_args_rejects_unknown_llm() -> None:
    with pytest.raises(SystemExit):
        parse_args(["--llm", "openai"])


def test_main_logs_arguments_and_returns_zero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    (tmp_path / "data" / "input").mkdir(parents=True)
    write_pdf(tmp_path / "data" / "input" / "doc.pdf", ["1.1 Productidentificatie"])
    assert main(["--llm", "none"]) == 0
    logging.shutdown()
    (log_file,) = (tmp_path / "logs").glob("run_*.log")
    assert "llm=none" in log_file.read_text(encoding="utf-8")


def test_list_pdfs_is_sorted_and_only_pdfs(tmp_path: Path) -> None:
    for name in ("b.pdf", "a.pdf", "notes.txt"):
        (tmp_path / name).write_text("x", encoding="utf-8")
    assert [p.name for p in list_pdfs(tmp_path)] == ["a.pdf", "b.pdf"]


def test_resolve_trade_name_hidden_matches_rule_visible_is_primary() -> None:
    overlays = [Overlay("Foo", "FOO 300ML*12", 0)]
    assert resolve_trade_name("Foo", overlays) == ("FOO 300ML*12", "Foo", ["overlay_detected"])


def test_resolve_trade_name_visible_matches_rule_also_flags() -> None:
    overlays = [Overlay("Foo", "FOO 300ML*12", 0)]
    assert resolve_trade_name("FOO 300ML*12", overlays) == (
        "FOO 300ML*12",
        "Foo",
        ["overlay_detected"],
    )


def test_resolve_trade_name_compares_with_whitespace_normalised() -> None:
    overlays = [Overlay("Foo Bar", "FOO", 0)]
    assert resolve_trade_name("Foo   Bar ", overlays)[2] == ["overlay_detected"]


def test_resolve_trade_name_unrelated_overlay_gives_no_warning() -> None:
    overlays = [Overlay("63.0", "", 0), Overlay("Bladzijde: 1/10", "", 0)]
    assert resolve_trade_name("Foo", overlays) == ("Foo", None, [])


def test_resolve_trade_name_no_overlays_keeps_rule_value() -> None:
    assert resolve_trade_name("Foo", []) == ("Foo", None, [])


def test_resolve_trade_name_missing_rule_value_warns() -> None:
    assert resolve_trade_name(None, [Overlay("Foo", "FOO", 0)]) == (
        None,
        None,
        ["trade_name_not_found"],
    )


def test_resolve_trade_name_nothing_on_top_keeps_hidden_name() -> None:
    assert resolve_trade_name("Foo", [Overlay("Foo", "", 0)]) == ("Foo", None, ["overlay_detected"])


def test_main_with_gemini_and_no_key_exits_2_before_any_document(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    (tmp_path / "data" / "input").mkdir(parents=True)
    with pymupdf.open() as document:
        document.new_page().insert_text((72, 72), "1.1 Productidentificatie")
        document.save(tmp_path / "data" / "input" / "doc.pdf")
    assert main(["--llm", "gemini"]) == 2
    logging.shutdown()
    (log_file,) = (tmp_path / "logs").glob("run_*.log")
    log_text = log_file.read_text(encoding="utf-8")
    assert "--llm gemini needs GEMINI_API_KEY" in log_text
    assert "step=slice" not in log_text


def test_status_failed_when_any_field_is_missing() -> None:
    assert decide_status(None, None, None, []) == "failed"
    assert decide_status("Foo", "20/04/2026", None, []) == "failed"
    assert decide_status("Foo", None, ["H319"], []) == "failed"


def test_status_needs_review_with_overlay_warning() -> None:
    assert decide_status("FOO", "20/04/2026", ["H319"], ["overlay_detected"]) == "needs_review"


def test_status_needs_review_when_llm_disagrees() -> None:
    warnings = ["llm_disagrees:revision_date"]
    assert decide_status("Foo", "20/04/2026", ["H319"], warnings) == "needs_review"


def test_status_ok_when_clean() -> None:
    assert decide_status("Foo", "20/04/2026", ["H319"], []) == "ok"


def test_status_needs_review_when_2_2_has_no_codes() -> None:
    # [] may hide a code format the rule misses ("H 225"): a false alarm beats a missed hazard
    assert decide_status("Foo", "20/04/2026", [], ["no_hazard_codes_in_2_2"]) == "needs_review"


def write_pdf(path: Path, lines: list[str]) -> None:
    """Write a one-page PDF with the given text lines."""
    with pymupdf.open() as document:
        document.new_page().insert_text((72, 72), "\n".join(lines))
        document.save(path)


def test_process_document_complete_sds_is_ok(tmp_path: Path) -> None:
    pdf_path = tmp_path / "doc.pdf"
    write_pdf(
        pdf_path,
        [
            "Afdrukdatum: 08.07.2026",
            "herzien op: 20.04.2026",
            "1.1 Productidentificatie",
            "Handelsnaam: Foo",
            "1.2 Gebruik",
            "2.2 Etiketteringselementen",
            "H319 Veroorzaakt ernstige oogirritatie.",
            "2.3 Andere gevaren",
        ],
    )

    record, meta = process_document(pdf_path, None, "run-1")

    assert (record.document_id, record.source_file) == ("doc", "doc.pdf")
    assert (record.trade_name, record.trade_name_alternative) == ("Foo", None)
    assert record.revision_date == "20/04/2026"
    assert (record.hazard_statements, record.hazard_statements_text) == (["H319"], "H319")
    assert (record.status, record.warnings) == ("ok", [])
    assert record.evidence["trade_name"] == "Handelsnaam: Foo"
    assert record.evidence["revision_date"] == "herzien op: 20.04.2026"
    assert record.llm is None and meta is None
    assert record.run_id == "run-1"


def test_process_document_without_2_2_and_date_fails(tmp_path: Path) -> None:
    pdf_path = tmp_path / "doc.pdf"
    write_pdf(pdf_path, ["1.1 Productidentificatie", "Handelsnaam: Foo", "1.2 Gebruik"])

    record, _ = process_document(pdf_path, None, "run-1")

    assert record.hazard_statements is None and record.hazard_statements_text is None
    assert record.status == "failed"
    assert record.warnings == ["section_2_2_not_found", "revision_date_not_found"]


def test_section_warnings_name_each_missing_section() -> None:
    assert section_warnings({"1.1": None, "2.2": "2.2 Etiket"}) == ["section_1_1_not_found"]


def test_value_warnings_empty_codes_differ_from_missing_codes() -> None:
    assert value_warnings("20/04/2026", []) == ["no_hazard_codes_in_2_2"]
    assert value_warnings("20/04/2026", None) == []
    assert value_warnings(None, ["H319"]) == ["revision_date_not_found"]


def test_build_evidence_keeps_start_of_2_2_and_skips_missing() -> None:
    evidence = build_evidence(None, "herzien op: 20.04.2026", "x" * 300, None)
    assert evidence == {"revision_date": "herzien op: 20.04.2026", "hazard_statements": "x" * 200}


def test_use_llm_name_only_when_rules_found_none() -> None:
    llm = LlmCheck(fields=LlmFields(trade_name="Foo", revision_date=None, hazard_codes=[]))
    assert use_llm_name(None, llm) == ("Foo", ["trade_name_from_llm"])
    assert use_llm_name("Bar", llm) == ("Bar", [])
    assert use_llm_name(None, LlmCheck(fields=None)) == (None, [])
    assert use_llm_name(None, None) == (None, [])


def test_llm_second_reader_does_nothing_without_client() -> None:
    rules = LlmFields(trade_name="Foo", revision_date=None, hazard_codes=[])
    slices = {"1.1": None, "2.2": None}
    assert llm_second_reader("doc", None, "header", slices, rules) == (None, [], None)


def test_run_broken_pdf_is_failed_and_others_are_still_written(tmp_path: Path) -> None:
    input_dir, output_dir = tmp_path / "in", tmp_path / "out"
    input_dir.mkdir()
    good = ["herzien op: 20.04.2026", "1.1 Product", "Handelsnaam: Foo", "1.2 Gebruik"]
    write_pdf(input_dir / "a.pdf", good + ["2.2 Etiket", "H319", "2.3 Andere"])
    (input_dir / "b.pdf").write_text("this is not a PDF", encoding="utf-8")
    write_pdf(input_dir / "c.pdf", good + ["2.2 Etiket", "H225", "2.3 Andere"])

    records, documents = run(input_dir, output_dir, None, "run-1")

    assert [r.status for r in records] == ["ok", "failed", "ok"]
    assert [d["file"] for d in documents] == ["a.pdf", "b.pdf", "c.pdf"]
    lines = (output_dir / "records.jsonl").read_text(encoding="utf-8").splitlines()
    assert [SdsRecord.model_validate_json(line).document_id for line in lines] == ["a", "b", "c"]


def test_failed_record_has_nothing_extracted() -> None:
    record = failed_record(Path("data/input/doc.pdf"), "run-1")
    assert (record.document_id, record.source_file, record.status) == ("doc", "doc.pdf", "failed")
    assert record.trade_name is None and record.hazard_statements is None


def test_write_records_one_json_per_line_utf8(tmp_path: Path) -> None:
    record = failed_record(Path("België.pdf"), "run-1")
    out = tmp_path / "new" / "records.jsonl"
    write_records([record, record], out)
    lines = out.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    assert SdsRecord.model_validate_json(lines[0]).document_id == "België"


def call(input_tokens: int, output_tokens: int, latency: float | None) -> dict:
    return {
        "model_id": "m",
        "latency_seconds": latency,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
    }


DOCUMENTS = [
    {"file": "a.pdf", "status": "ok", "warnings": [], "seconds": 0.5, "llm": call(500, 60, 1.0)},
    {
        "file": "b.pdf",
        "status": "needs_review",
        "warnings": ["llm_failed"],
        "seconds": 0.4,
        "llm": call(0, 0, None),
    },
    {"file": "c.pdf", "status": "failed", "warnings": [], "seconds": 0.1, "llm": None},
]


def test_llm_summary_counts_requests_failures_tokens_and_cost() -> None:
    summary = llm_summary(DOCUMENTS, enabled=True)
    assert (summary["requests"], summary["failed_requests"]) == (2, 1)
    assert (summary["input_tokens"], summary["output_tokens"]) == (500, 60)
    assert summary["average_latency_seconds"] == 1.0
    assert summary["estimated_cost_usd"] == pytest.approx(0.000215)
    assert summary["estimated_cost_usd_per_1000_documents"] == pytest.approx(0.1075)


def test_llm_summary_when_off_says_only_disabled() -> None:
    assert llm_summary(DOCUMENTS, enabled=False) == {"enabled": False}


def test_status_counts_include_zero_counts() -> None:
    assert status_counts(DOCUMENTS[:1]) == {"ok": 1, "needs_review": 0, "failed": 0}


def test_git_commit_outside_a_repository_is_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    assert git_commit() is None


def test_build_manifest_has_run_info_and_per_document_results() -> None:
    started = datetime(2026, 12, 12, 14, 0, 0, tzinfo=UTC)
    finished = datetime(2026, 12, 12, 14, 0, 3, tzinfo=UTC)
    manifest = build_manifest("run-1", started, finished, DOCUMENTS, llm_enabled=False)
    assert manifest["duration_seconds"] == 3.0
    assert manifest["started_at"] == "2026-12-12T14:00:00+00:00"
    assert set(manifest["libraries"]) == {"pymupdf", "pydantic", "google-genai"}
    assert manifest["llm"] == {"enabled": False}
    assert manifest["documents"][2] == {
        "file": "c.pdf",
        "status": "failed",
        "warnings": [],
        "seconds": 0.1,
    }
    json.dumps(manifest)  # must be JSON-serialisable


def test_run_writes_manifest_next_to_records(tmp_path: Path) -> None:
    input_dir, output_dir = tmp_path / "in", tmp_path / "out"
    input_dir.mkdir()
    write_pdf(input_dir / "a.pdf", ["1.1 Product", "Handelsnaam: Foo", "1.2 Gebruik"])
    run(input_dir, output_dir, None, "run-1")
    manifest = json.loads((output_dir / "run_manifest.json").read_text(encoding="utf-8"))
    assert manifest["run_id"] == "run-1"
    assert manifest["status_counts"] == {"ok": 0, "needs_review": 0, "failed": 1}


def test_llm_settings_record_model_temperature_and_prices() -> None:
    settings = llm_settings()
    assert settings["model_id"] == "gemini-3.1-flash-lite"
    assert settings["temperature"] == 0.0
    assert settings["price_usd_per_1m_tokens"] == {"input": 0.25, "output": 1.5}


def test_format_summary_aligns_columns_and_marks_missing_values() -> None:
    complete = failed_record(Path("a.pdf"), "run-1").model_copy(
        update={
            "status": "ok",
            "trade_name": "Foo Bar",
            "revision_date": "20/04/2026",
            "hazard_statements": ["H225", "H319"],
            "hazard_statements_text": "H225, H319",
        }
    )
    lines = format_summary([complete, failed_record(Path("broken.pdf"), "run-1")]).splitlines()
    assert lines[0].split() == [
        "file",
        "status",
        "trade",
        "name",
        "revision",
        "date",
        "hazard",
        "codes",
    ]
    assert "Foo Bar" in lines[1] and "20/04/2026" in lines[1] and "H225, H319" in lines[1]
    assert lines[2].split() == ["broken.pdf", "failed", "-", "-", "-"]
    assert lines[0].index("status") == lines[1].index("ok") == lines[2].index("failed")


def test_format_summary_empty_codes_differ_from_missing() -> None:
    no_codes = failed_record(Path("a.pdf"), "run-1").model_copy(
        update={"hazard_statements": [], "hazard_statements_text": ""}
    )
    assert format_summary([no_codes]).splitlines()[1].split() == ["a.pdf", "failed", "-", "-"]


@pytest.mark.parametrize("input_files", [None, [], ["notes.txt"]])
def test_main_without_input_pdfs_exits_3_and_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, input_files: list[str] | None
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    input_dir = tmp_path / "data" / "input"
    if input_files is not None:  # None = folder missing, [] = empty folder
        input_dir.mkdir(parents=True)
        for name in input_files:
            (input_dir / name).write_text("x", encoding="utf-8")

    assert main(["--llm", "none"]) == 3
    logging.shutdown()
    assert not (tmp_path / "output").exists()
    (log_file,) = (tmp_path / "logs").glob("run_*.log")
    assert "copy the SDS PDFs into it" in log_file.read_text(encoding="utf-8")


def test_llm_check_names_the_rule_comparison() -> None:
    check = LlmCheck(fields=None, agrees_with_rules={"trade_name": True})
    assert check.model_dump() == {"fields": None, "agrees_with_rules": {"trade_name": True}}


def test_matching_overlay_on_hidden_text() -> None:
    stamp = Overlay("Foo Kitchen", "FOO 300ML*12", 0)
    assert matching_overlay("Foo  Kitchen", [Overlay("63.0", "", 0), stamp]) is stamp


def test_matching_overlay_on_visible_text() -> None:
    stamp = Overlay("Foo Kitchen", "FOO 300ML*12", 0)
    assert matching_overlay("FOO 300ML*12", [stamp]) is stamp


def test_matching_overlay_ignores_page_number_overlay() -> None:
    assert matching_overlay("Foo", [Overlay("Bladzijde: 1/10", "", 0)]) is None


def test_matching_overlay_without_rule_value_is_none() -> None:
    assert matching_overlay(None, [Overlay("Foo", "FOO", 0)]) is None


def test_build_evidence_shows_the_stamp_over_the_trade_name() -> None:
    stamp = Overlay("Foo Kitchen", "FOO 300ML*12", 0)
    evidence = build_evidence("Handelsnaam: Foo Kitchen", None, None, stamp)
    assert evidence == {
        "trade_name": "Handelsnaam: Foo Kitchen",
        "trade_name_overlay": "page=1 hidden='Foo Kitchen' visible='FOO 300ML*12'",
    }


def test_build_evidence_without_stamp_has_no_overlay_key() -> None:
    assert "trade_name_overlay" not in build_evidence("Handelsnaam: Foo", None, None, None)


def test_build_evidence_codes_are_the_lines_with_codes() -> None:
    section = "2.2 Etiketteringselementen\nGevarenaanduidingen\nH319 Veroorzaakt oogirritatie."
    assert build_evidence(None, None, section, None) == {
        "hazard_statements": "H319 Veroorzaakt oogirritatie."
    }


def test_build_evidence_codes_fall_back_to_start_of_2_2_without_codes() -> None:
    section = "2.2 Etiketteringselementen\nNiet van toepassing"
    assert build_evidence(None, None, section, None) == {"hazard_statements": section}
