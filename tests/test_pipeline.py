"""Tests for the record schema and the pipeline (status logic, per-document failure)."""

import pytest
from pydantic import ValidationError

from sds_extraction.schema import SdsRecord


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
