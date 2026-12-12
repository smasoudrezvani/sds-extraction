"""Tests for the record schema and the pipeline (status logic, per-document failure)."""

import logging
import re
from pathlib import Path

import pymupdf
import pytest
from pydantic import ValidationError

from sds_extraction.cli import list_pdfs, log_document, main, make_run_id, parse_args
from sds_extraction.logging_setup import setup_logging
from sds_extraction.pdf_reader import Overlay
from sds_extraction.pipeline import decide_status, resolve_trade_name
from sds_extraction.schema import SdsRecord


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
    assert main(["--llm", "none"]) == 0
    logging.shutdown()
    (log_file,) = (tmp_path / "logs").glob("run_*.log")
    assert "llm=none" in log_file.read_text(encoding="utf-8")


def test_list_pdfs_is_sorted_and_only_pdfs(tmp_path: Path) -> None:
    for name in ("b.pdf", "a.pdf", "notes.txt"):
        (tmp_path / name).write_text("x", encoding="utf-8")
    assert [p.name for p in list_pdfs(tmp_path)] == ["a.pdf", "b.pdf"]


def test_log_document_logs_slices_date_and_codes(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    pdf_path = tmp_path / "doc.pdf"
    lines = [
        "Afdrukdatum: 08.07.2026",
        "herzien op: 20.04.2026",
        "1.1 Productidentificatie",
        "Handelsnaam: Foo",
        "1.2 Gebruik",
        "2.2 Etiket",
        "H319 Veroorzaakt ernstige oogirritatie.",
        "2.3 Andere gevaren",
    ]
    with pymupdf.open() as document:
        page = document.new_page()
        page.insert_text((72, 72), "\n".join(lines))
        document.save(pdf_path)

    with caplog.at_level(logging.DEBUG):
        log_document(pdf_path)

    assert "doc=doc step=slice section=1.1 chars=" in caplog.text
    assert "Handelsnaam: Foo" in caplog.text
    assert "step=trade_name rule='Foo'" in caplog.text
    assert "step=trade_name value='Foo' alternative=None warnings=[]" in caplog.text
    assert "step=date value=20/04/2026 source='herzien op: 20.04.2026'" in caplog.text
    assert "step=codes value=['H319']" in caplog.text


def test_log_document_without_2_2_logs_codes_none(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    pdf_path = tmp_path / "doc.pdf"
    with pymupdf.open() as document:
        document.new_page().insert_text((72, 72), "1.1 Productidentificatie\nHandelsnaam: Foo")
        document.save(pdf_path)

    with caplog.at_level(logging.INFO):
        log_document(pdf_path)

    assert "step=codes value=None" in caplog.text
    assert "step=date value=None" in caplog.text
    assert "warnings=['trade_name_not_found']" in caplog.text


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


def test_status_ok_with_only_no_hazard_codes_warning() -> None:
    assert decide_status("Foo", "20/04/2026", [], ["no_hazard_codes_in_2_2"]) == "ok"
