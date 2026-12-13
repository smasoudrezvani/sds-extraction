"""Process one SDS document end to end and run the whole input folder."""

import json
import logging
import platform
import subprocess
import time
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path

from google import genai

from sds_extraction.llm import (
    MAX_OUTPUT_TOKENS,
    MODEL_ID,
    PRICE_USD_PER_1M_INPUT_TOKENS,
    PRICE_USD_PER_1M_OUTPUT_TOKENS,
    PROMPT_VERSION,
    TEMPERATURE,
    call_llm,
    check_llm_fields,
    compare,
    disagreements,
    estimate_cost_usd,
)
from sds_extraction.pdf_reader import Overlay, clean, find_overlays, read_pages
from sds_extraction.rules import (
    code_lines,
    extract_hazard_codes,
    extract_revision_date,
    extract_trade_name,
    format_codes,
)
from sds_extraction.schema import LlmCheck, LlmFields, SdsRecord, Status
from sds_extraction.sections import join_pages, page_one_head, slice_section

logger = logging.getLogger(__name__)

PIPELINE_VERSION = version("sds-extraction")  # from pyproject.toml, example: "0.1.0"
# Subsections we slice: (name, start number, end number). example: 2.2 runs up to the 2.3 heading.
SECTIONS = (("1.1", "1.1", "1.2"), ("2.2", "2.2", "2.3"))
# Page-1 lines searched for the revision date; the label sits on line 3-5 in typical headers.
HEADER_LINES = 15
EVIDENCE_CHARS = 200  # characters of the 2.2 slice kept as evidence for the codes
# Evidence for a stamped trade name (1-based page). example: page=1 hidden='Foo' visible='FOO 1L'
OVERLAY_EVIDENCE = "page={page} hidden='{hidden}' visible='{visible}'"
PDF_PATTERN = "*.pdf"  # example: data/input/example.pdf
RECORDS_FILE = "records.jsonl"  # one SdsRecord per line, example: output/records.jsonl
SECONDS_DECIMALS = 2  # processing time per document, example: 0.41
MANIFEST_FILE = "run_manifest.json"  # example: output/run_manifest.json
JSON_INDENT = 2
COST_DECIMALS = 6  # dollars, example: 0.000984
DOCUMENTS_PER_COST_UNIT = 1000  # cost is also reported per 1,000 documents
LLM_PROVIDER = "gemini"
LIBRARIES = ("pymupdf", "pydantic", "google-genai")  # versions recorded in the manifest
GIT_COMMIT_COMMAND = ("git", "rev-parse", "HEAD")
GIT_TIMEOUT_SECONDS = 5

# Which name becomes trade_name when a stamp covers it: "visible" (what a reader sees) or "hidden"
# (the supplier's original text). The other one goes to trade_name_alternative.
PRIMARY_TRADE_NAME = "visible"
WARNING_OVERLAY = "overlay_detected"
WARNING_NO_TRADE_NAME = "trade_name_not_found"
WARNING_NO_DATE = "revision_date_not_found"
WARNING_NO_CODES = "no_hazard_codes_in_2_2"
WARNING_SECTION_MISSING = "section_{number}_not_found"  # example: "section_2_2_not_found"
WARNING_LLM_FAILED = "llm_failed"
WARNING_NAME_FROM_LLM = "trade_name_from_llm"
# Warnings that are information only and do not send a record to review. Empty on purpose:
# "no codes in 2.2" can also mean a code format the rule misses ("H 225"), so a person checks it.
INFO_ONLY_WARNINGS: tuple[str, ...] = ()


def matching_overlay(rule_value: str | None, overlays: list[Overlay]) -> Overlay | None:
    """Return the overlay that covers the trade name: its hidden or visible text equals the rule value.

    Whitespace is normalised. The first match wins; None if there is no rule value or no match.
    """
    if rule_value is None:
        return None
    target = clean(rule_value)
    return next((o for o in overlays if target in (o.hidden_text, o.visible_text)), None)


def resolve_trade_name(
    rule_value: str | None, overlays: list[Overlay]
) -> tuple[str | None, str | None, list[str]]:
    """Decide trade_name and trade_name_alternative when a white box may cover the name.

    The trade-name stamp is the overlay found by matching_overlay. Other overlays (page numbers,
    footers) are only logged.

    Args:
        rule_value: Trade name found by the rule in section 1.1, or None.
        overlays: Covered texts found on the page.

    Returns:
        (trade_name, trade_name_alternative, warnings).
    """
    if rule_value is None:
        return None, None, [WARNING_NO_TRADE_NAME]
    stamp = matching_overlay(rule_value, overlays)
    for overlay in overlays:
        if overlay is not stamp:
            logger.debug(
                "step=trade_name unrelated overlay hidden=%r visible=%r",
                overlay.hidden_text,
                overlay.visible_text,
            )
    if stamp is None:
        return rule_value, None, []
    names = {"visible": stamp.visible_text, "hidden": stamp.hidden_text}
    primary = names.pop(PRIMARY_TRADE_NAME)
    (other,) = names.values()
    if not primary:  # nothing painted on top: the other text is the only name
        return other, None, [WARNING_OVERLAY]
    return primary, other, [WARNING_OVERLAY]


def decide_status(
    trade_name: str | None,
    revision_date: str | None,
    hazard_statements: list[str] | None,
    warnings: list[str],
) -> Status:
    """Status of one record: failed if a field is missing, needs_review if warned, else ok.

    Args:
        trade_name: Final trade name, or None.
        revision_date: Final revision date, or None.
        hazard_statements: Final codes; [] is a valid result, None means not extracted.
        warnings: All warnings for the record.

    Returns:
        "failed", "needs_review" or "ok".
    """
    if trade_name is None or revision_date is None or hazard_statements is None:
        return "failed"
    if any(warning not in INFO_ONLY_WARNINGS for warning in warnings):
        return "needs_review"
    return "ok"


def cut_sections(document_id: str, text: str) -> dict[str, str | None]:
    """Slice subsections 1.1 and 2.2 from the document text; log each slice."""
    slices = {name: slice_section(text, start, end) for name, start, end in SECTIONS}
    for name, section in slices.items():
        length = len(section) if section is not None else None
        logger.info("doc=%s step=slice section=%s chars=%s", document_id, name, length)
        logger.debug("doc=%s step=slice section=%s text=\n%s", document_id, name, section)
    return slices


def section_warnings(slices: dict[str, str | None]) -> list[str]:
    """Warn for every subsection that could not be cut out, e.g. "section_2_2_not_found"."""
    return [
        WARNING_SECTION_MISSING.format(number=name.replace(".", "_"))
        for name, section in slices.items()
        if section is None
    ]


def value_warnings(revision_date: str | None, hazard_codes: list[str] | None) -> list[str]:
    """Warn for a missing date and for a 2.2 section without codes ([] but not None)."""
    warnings = [WARNING_NO_DATE] if revision_date is None else []
    if hazard_codes == []:
        warnings.append(WARNING_NO_CODES)
    return warnings


def build_evidence(
    name_source: str | None,
    date_source: str | None,
    section_2_2: str | None,
    stamp: Overlay | None,
) -> dict[str, str]:
    """Source text per field: label line, stamp over the name, date text, lines with the codes.

    The code evidence falls back to the start of 2.2 when no line has a code.
    """
    sources = {
        "trade_name": name_source,
        "trade_name_overlay": OVERLAY_EVIDENCE.format(
            page=stamp.page_number + 1, hidden=stamp.hidden_text, visible=stamp.visible_text
        )
        if stamp is not None
        else None,
        "revision_date": date_source,
        "hazard_statements": (code_lines(section_2_2) or section_2_2[:EVIDENCE_CHARS])
        if section_2_2 is not None
        else None,
    }
    return {field: text for field, text in sources.items() if text is not None}


def use_llm_name(trade_name: str | None, llm: LlmCheck | None) -> tuple[str | None, list[str]]:
    """Use the checked LLM trade name only when the rules found none (warning trade_name_from_llm)."""
    if trade_name is None and llm is not None and llm.fields is not None and llm.fields.trade_name:
        return llm.fields.trade_name, [WARNING_NAME_FROM_LLM]
    return trade_name, []


def llm_second_reader(
    document_id: str,
    client: genai.Client | None,
    header: str,
    slices: dict[str, str | None],
    rules: LlmFields,
) -> tuple[LlmCheck | None, list[str], dict | None]:
    """Ask the LLM, check its answer against the source text and compare it with the rules.

    Returns:
        (LLM block for the record, warnings, call metadata for the manifest);
        (None, [], None) when the LLM is off (no client).
    """
    if client is None:
        return None, [], None
    fields, meta = call_llm(client, header, slices["1.1"], slices["2.2"])
    logger.info(
        "doc=%s step=llm model=%s latency=%ss input_tokens=%d output_tokens=%d cost_usd=%.6f",
        document_id,
        meta["model_id"],
        meta["latency_seconds"],
        meta["input_tokens"],
        meta["output_tokens"],
        estimate_cost_usd(meta["input_tokens"], meta["output_tokens"]),
    )
    if fields is None:
        return LlmCheck(fields=None), [WARNING_LLM_FAILED], meta
    checked, rejected = check_llm_fields(fields, header, slices["1.1"], slices["2.2"])
    agrees = compare(rules, checked)
    logger.info(
        "doc=%s step=llm fields=%s agrees_with_rules=%s", document_id, checked.model_dump(), agrees
    )
    return (
        LlmCheck(fields=checked, agrees_with_rules=agrees),
        rejected + disagreements(agrees),
        meta,
    )


def process_document(
    path: Path, client: genai.Client | None, run_id: str
) -> tuple[SdsRecord, dict | None]:
    """Extract one SDS: read, slice, rules, overlay, optional LLM check, status.

    Args:
        path: The PDF file.
        client: Gemini client, or None to run without the LLM.
        run_id: Id of this run, stored in the record.

    Returns:
        (the record, LLM call metadata or None when the LLM is off).
    """
    pages = read_pages(path)
    slices = cut_sections(path.stem, join_pages(pages))
    header = page_one_head(pages, HEADER_LINES)
    rule_name, name_source = extract_trade_name(slices["1.1"]) if slices["1.1"] else (None, None)
    overlays = find_overlays(path)
    stamp = matching_overlay(rule_name, overlays)
    trade_name, alternative, warnings = resolve_trade_name(rule_name, overlays)
    revision_date, date_source = extract_revision_date(header)
    codes = extract_hazard_codes(slices["2.2"]) if slices["2.2"] is not None else None
    warnings = section_warnings(slices) + warnings + value_warnings(revision_date, codes)
    rules = LlmFields(trade_name=rule_name, revision_date=revision_date, hazard_codes=codes or [])
    llm, llm_warnings, meta = llm_second_reader(path.stem, client, header, slices, rules)
    trade_name, name_warnings = use_llm_name(trade_name, llm)
    warnings += llm_warnings + name_warnings
    record = SdsRecord(
        document_id=path.stem,
        source_file=path.name,
        trade_name=trade_name,
        trade_name_alternative=alternative,
        revision_date=revision_date,
        hazard_statements=codes,
        hazard_statements_text=format_codes(codes) if codes is not None else None,
        status=decide_status(trade_name, revision_date, codes, warnings),
        warnings=warnings,
        evidence=build_evidence(name_source, date_source, slices["2.2"], stamp),
        llm=llm,
        run_id=run_id,
        pipeline_version=PIPELINE_VERSION,
    )
    return record, meta


def list_pdfs(input_dir: Path) -> list[Path]:
    """Return the PDF files in a folder, sorted by name so every run has the same order."""
    return sorted(input_dir.glob(PDF_PATTERN))


def failed_record(path: Path, run_id: str) -> SdsRecord:
    """Record for a document that crashed: nothing extracted, status failed (cause is in the log)."""
    return SdsRecord(
        document_id=path.stem,
        source_file=path.name,
        trade_name=None,
        trade_name_alternative=None,
        revision_date=None,
        hazard_statements=None,
        hazard_statements_text=None,
        status="failed",
        run_id=run_id,
        pipeline_version=PIPELINE_VERSION,
    )


def write_records(records: list[SdsRecord], path: Path) -> None:
    """Write one record per line as JSON (UTF-8); create the folder if needed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [record.model_dump_json() + "\n" for record in records]
    path.write_text("".join(lines), encoding="utf-8")


def run(
    input_dir: Path, output_dir: Path, client: genai.Client | None, run_id: str
) -> tuple[list[SdsRecord], list[dict]]:
    """Process every PDF in sorted order; one failing document never stops the run.

    Args:
        input_dir: Folder with the PDFs.
        output_dir: Folder for records.jsonl.
        client: Gemini client, or None to run without the LLM.
        run_id: Id of this run.

    Returns:
        (records, per-document info: file, status, warnings, seconds, llm call metadata).
        Also writes records.jsonl and run_manifest.json to output_dir.
    """
    started_at = datetime.now(UTC)
    records, documents = [], []
    for path in list_pdfs(input_dir):
        started = time.perf_counter()
        meta = None
        try:
            record, meta = process_document(path, client, run_id)
        except Exception:  # any error in one document: record it as failed and continue
            logger.exception("doc=%s step=process failed", path.stem)
            record = failed_record(path, run_id)
        logger.info(
            "doc=%s step=record %s", path.stem, record.model_dump_json(exclude={"evidence"})
        )
        records.append(record)
        seconds = round(time.perf_counter() - started, SECONDS_DECIMALS)
        documents.append(
            {
                "file": path.name,
                "status": record.status,
                "warnings": record.warnings,
                "seconds": seconds,
                "llm": meta,
            }
        )
    write_records(records, output_dir / RECORDS_FILE)
    manifest = build_manifest(run_id, started_at, datetime.now(UTC), documents, client is not None)
    write_json(manifest, output_dir / MANIFEST_FILE)
    logger.info("step=run documents=%d output=%s", len(records), output_dir)
    return records, documents


def git_commit() -> str | None:
    """Return the current git commit hash, or None if git or the repository is not available."""
    try:
        result = subprocess.run(
            GIT_COMMIT_COMMAND,
            capture_output=True,
            text=True,
            check=True,
            timeout=GIT_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.strip()


def status_counts(documents: list[dict]) -> dict[str, int]:
    """Count documents per status, e.g. {"ok": 1, "needs_review": 2, "failed": 0}."""
    statuses = [document["status"] for document in documents]
    return {status: statuses.count(status) for status in ("ok", "needs_review", "failed")}


def llm_settings() -> dict:
    """Fixed LLM settings of this pipeline version, recorded so a run can be reproduced."""
    return {
        "provider": LLM_PROVIDER,
        "model_id": MODEL_ID,
        "temperature": TEMPERATURE,
        "max_output_tokens": MAX_OUTPUT_TOKENS,
        "prompt_version": PROMPT_VERSION,
        "price_usd_per_1m_tokens": {
            "input": PRICE_USD_PER_1M_INPUT_TOKENS,
            "output": PRICE_USD_PER_1M_OUTPUT_TOKENS,
        },
    }


def llm_summary(documents: list[dict], enabled: bool) -> dict:
    """LLM settings and usage for the run: requests, failures, tokens, latency, estimated cost."""
    if not enabled:
        return {"enabled": False}
    calls = [document["llm"] for document in documents if document["llm"] is not None]
    input_tokens = sum(call["input_tokens"] for call in calls)
    output_tokens = sum(call["output_tokens"] for call in calls)
    latencies = [call["latency_seconds"] for call in calls if call["latency_seconds"] is not None]
    cost = estimate_cost_usd(input_tokens, output_tokens)
    per_1000 = cost / len(calls) * DOCUMENTS_PER_COST_UNIT if calls else None
    return {
        "enabled": True,
        **llm_settings(),
        "requests": len(calls),
        "failed_requests": sum(WARNING_LLM_FAILED in d["warnings"] for d in documents),
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "average_latency_seconds": (
            round(sum(latencies) / len(latencies), SECONDS_DECIMALS) if latencies else None
        ),
        "estimated_cost_usd": round(cost, COST_DECIMALS),
        "estimated_cost_usd_per_1000_documents": (
            round(per_1000, COST_DECIMALS) if per_1000 is not None else None
        ),
    }


def build_manifest(
    run_id: str,
    started_at: datetime,
    finished_at: datetime,
    documents: list[dict],
    llm_enabled: bool,
) -> dict:
    """Everything needed to reproduce and audit a run: versions, settings, timings, results."""
    return {
        "run_id": run_id,
        "started_at": started_at.isoformat(timespec="seconds"),
        "finished_at": finished_at.isoformat(timespec="seconds"),
        "duration_seconds": round((finished_at - started_at).total_seconds(), SECONDS_DECIMALS),
        "git_commit": git_commit(),
        "pipeline_version": PIPELINE_VERSION,
        "python_version": platform.python_version(),
        "platform": platform.platform(),
        "libraries": {name: version(name) for name in LIBRARIES},
        "llm": llm_summary(documents, llm_enabled),
        "status_counts": status_counts(documents),
        "documents": [
            {key: d[key] for key in ("file", "status", "warnings", "seconds")} for d in documents
        ],
    }


def write_json(data: dict, path: Path) -> None:
    """Write a dict as indented UTF-8 JSON; create the folder if needed."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=JSON_INDENT, ensure_ascii=False), encoding="utf-8")
