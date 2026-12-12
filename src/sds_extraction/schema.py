"""Pydantic models for the output record and the LLM answer."""

from typing import Literal

from pydantic import BaseModel, Field

Status = Literal["ok", "needs_review", "failed"]


class LlmFields(BaseModel):
    """The three fields as the LLM reads them (also the JSON schema sent to the LLM)."""

    trade_name: str | None
    revision_date: str | None
    hazard_codes: list[str]


class LlmCheck(BaseModel):
    """LLM answer after the code checks, plus its comparison with the rules.

    agrees_with_rules: per field, does the checked LLM value equal the rule value before overlay
    resolution.
    """

    fields: LlmFields | None
    agrees_with_rules: dict[str, bool] = Field(default_factory=dict)


class SdsRecord(BaseModel):
    """One output line in records.jsonl: the extracted fields for one SDS document."""

    document_id: str
    source_file: str
    trade_name: str | None
    trade_name_alternative: str | None
    revision_date: str | None  # dd/mm/yyyy
    hazard_statements: list[str] | None  # [] = section found, no codes; None = not extracted
    hazard_statements_text: str | None  # codes joined with ", "
    status: Status
    warnings: list[str] = Field(default_factory=list)
    evidence: dict[str, str] = Field(default_factory=dict)  # field name -> source text
    llm: LlmCheck | None = None
    run_id: str
    pipeline_version: str
