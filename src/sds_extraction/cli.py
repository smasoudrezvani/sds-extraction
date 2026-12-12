"""Command-line entry point: run the extraction pipeline on a folder of PDFs."""

import argparse
import logging
import os
import secrets
from datetime import UTC, datetime
from pathlib import Path

from dotenv import load_dotenv
from google import genai

from sds_extraction.llm import (
    call_llm,
    check_llm_fields,
    compare,
    disagreements,
    estimate_cost_usd,
)
from sds_extraction.logging_setup import setup_logging
from sds_extraction.pdf_reader import find_overlays, read_pages
from sds_extraction.pipeline import resolve_trade_name
from sds_extraction.rules import extract_hazard_codes, extract_revision_date, extract_trade_name
from sds_extraction.schema import LlmFields
from sds_extraction.sections import join_pages, page_one_head, slice_section

logger = logging.getLogger(__name__)

LOG_DIR = Path("logs")
DEFAULT_INPUT_DIR = Path("data/input")
DEFAULT_OUTPUT_DIR = Path("output")
LLM_CHOICES = ("gemini", "none")
RUN_ID_TIME_FORMAT = "%Y%m%dT%H%M%SZ"  # example: 20261212T130311Z
RUN_ID_RANDOM_BYTES = 3  # 3 bytes = 6 hex characters, example: a1b2c3
PDF_PATTERN = "*.pdf"  # example: data/input/example.pdf
# Subsections we slice: (name, start number, end number). example: 2.2 runs up to the 2.3 heading.
SECTIONS = (("1.1", "1.1", "1.2"), ("2.2", "2.2", "2.3"))
# Page-1 lines searched for the revision date; the label sits on line 3-5 in typical headers.
HEADER_LINES = 15
ENV_FILE = Path(".env")  # optional; loaded from the folder the command runs in
API_KEY_ENV = "GEMINI_API_KEY"
EXIT_MISSING_KEY = 2
WARNING_LLM_FAILED = "llm_failed"


def make_run_id() -> str:
    """Return a unique run id: UTC timestamp + 6 random hex characters."""
    timestamp = datetime.now(UTC).strftime(RUN_ID_TIME_FORMAT)
    return f"{timestamp}-{secrets.token_hex(RUN_ID_RANDOM_BYTES)}"


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    """Parse the command-line arguments.

    Args:
        argv: Arguments without the program name; None means sys.argv.

    Returns:
        Namespace with input_dir, output_dir and llm.
    """
    parser = argparse.ArgumentParser(
        prog="sds-extract", description="Extract fields from SDS PDFs."
    )
    parser.add_argument("--input-dir", type=Path, default=DEFAULT_INPUT_DIR)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--llm", choices=LLM_CHOICES, default="none")
    return parser.parse_args(argv)


def list_pdfs(input_dir: Path) -> list[Path]:
    """Return the PDF files in a folder, sorted by name so every run has the same order."""
    return sorted(input_dir.glob(PDF_PATTERN))


def log_llm_check(
    path: Path, client: genai.Client, header: str, slices: dict[str, str | None], rules: LlmFields
) -> None:
    """Ask the LLM, check its answer against the source text and log the comparison."""
    fields, meta = call_llm(client, header, slices["1.1"], slices["2.2"])
    cost = estimate_cost_usd(meta["input_tokens"], meta["output_tokens"])
    logger.info(
        "doc=%s step=llm model=%s latency=%ss input_tokens=%d output_tokens=%d cost_usd=%.6f",
        path.stem,
        meta["model_id"],
        meta["latency_seconds"],
        meta["input_tokens"],
        meta["output_tokens"],
        cost,
    )
    if fields is None:
        logger.warning("doc=%s step=llm warning=%s", path.stem, WARNING_LLM_FAILED)
        return
    checked, rejected = check_llm_fields(fields, header, slices["1.1"], slices["2.2"])
    agrees = compare(rules, checked)
    logger.info("doc=%s step=llm fields=%s rejected=%s", path.stem, checked.model_dump(), rejected)
    logger.info("doc=%s step=llm agrees=%s warnings=%s", path.stem, agrees, disagreements(agrees))


def log_document(path: Path, client: genai.Client | None = None) -> None:
    """Read one PDF and log slices, trade name, date and codes (temporary, until block 5)."""
    pages = read_pages(path)
    text = join_pages(pages)
    slices: dict[str, str | None] = {}
    for name, start, end in SECTIONS:
        slices[name] = slice_section(text, start, end)
        length = len(slices[name]) if slices[name] is not None else None
        logger.info("doc=%s step=slice section=%s chars=%s", path.stem, name, length)
        logger.debug("doc=%s step=slice section=%s text=\n%s", path.stem, name, slices[name])
    section_1_1 = slices["1.1"]
    rule_name, name_source = extract_trade_name(section_1_1) if section_1_1 else (None, None)
    logger.info("doc=%s step=trade_name rule=%r source=%r", path.stem, rule_name, name_source)
    trade_name, alternative, warnings = resolve_trade_name(rule_name, find_overlays(path))
    logger.info(
        "doc=%s step=trade_name value=%r alternative=%r warnings=%s",
        path.stem,
        trade_name,
        alternative,
        warnings,
    )
    header = page_one_head(pages, HEADER_LINES)
    revision_date, evidence = extract_revision_date(header)
    logger.info("doc=%s step=date value=%s source=%r", path.stem, revision_date, evidence)
    section_2_2 = slices["2.2"]
    codes = extract_hazard_codes(section_2_2) if section_2_2 is not None else None
    logger.info("doc=%s step=codes value=%s", path.stem, codes)
    if client is not None:
        rules = LlmFields(
            trade_name=rule_name, revision_date=revision_date, hazard_codes=codes or []
        )
        log_llm_check(path, client, header, slices, rules)


def main(argv: list[str] | None = None) -> int:
    """Run the CLI and return the process exit code."""
    args = parse_args(argv)
    run_id = make_run_id()
    log_path = setup_logging(run_id, LOG_DIR)
    logger.info("run_id=%s log=%s", run_id, log_path)
    logger.info("input_dir=%s output_dir=%s llm=%s", args.input_dir, args.output_dir, args.llm)
    load_dotenv(ENV_FILE)
    client = None
    if args.llm == "gemini":
        api_key = os.environ.get(API_KEY_ENV)
        if not api_key:
            logger.error("--llm gemini needs %s: set it or put it in .env", API_KEY_ENV)
            return EXIT_MISSING_KEY
        client = genai.Client(api_key=api_key)
    for path in list_pdfs(args.input_dir):
        log_document(path, client)
    return 0
