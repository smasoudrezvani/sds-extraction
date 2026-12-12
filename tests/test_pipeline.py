"""Tests for the record schema and the pipeline (status logic, per-document failure)."""

import logging
from pathlib import Path

import pytest
from pydantic import ValidationError

from sds_extraction.logging_setup import setup_logging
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
