"""Command-line entry point: run the extraction pipeline on a folder of PDFs."""

import argparse
import logging
import os
import secrets
import sys
from datetime import UTC, datetime
from pathlib import Path

from dotenv import load_dotenv
from google import genai

from sds_extraction.logging_setup import setup_logging
from sds_extraction.pipeline import list_pdfs, run
from sds_extraction.schema import SdsRecord

logger = logging.getLogger(__name__)

LOG_DIR = Path("logs")
DEFAULT_INPUT_DIR = Path("data/input")
DEFAULT_OUTPUT_DIR = Path("output")
LLM_CHOICES = ("gemini", "none")
RUN_ID_TIME_FORMAT = "%Y%m%dT%H%M%SZ"  # example: 20261212T130311Z
RUN_ID_RANDOM_BYTES = 3  # 3 bytes = 6 hex characters, example: a1b2c3
ENV_FILE = Path(".env")  # optional; loaded from the folder the command runs in
API_KEY_ENV = "GEMINI_API_KEY"
EXIT_MISSING_KEY = 2
EXIT_NO_INPUT = 3  # input folder missing or without PDFs: nothing is written
SUMMARY_HEADER = ("file", "status", "trade name", "revision date", "hazard codes")
MISSING_VALUE = "-"  # shown in the summary for a field that could not be extracted
COLUMN_GAP = "  "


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


def format_summary(records: list[SdsRecord]) -> str:
    """Plain-text table of the run: one row per document, columns aligned."""
    rows = [SUMMARY_HEADER] + [
        (
            record.source_file,
            record.status,
            record.trade_name or MISSING_VALUE,
            record.revision_date or MISSING_VALUE,
            record.hazard_statements_text
            if record.hazard_statements is not None
            else MISSING_VALUE,
        )
        for record in records
    ]
    widths = [max(len(row[column]) for row in rows) for column in range(len(SUMMARY_HEADER))]
    lines = [COLUMN_GAP.join(cell.ljust(width) for cell, width in zip(row, widths)) for row in rows]
    return "\n".join(line.rstrip() for line in lines)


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
    if not list_pdfs(args.input_dir):
        logger.error("no PDF files in %s: copy the SDS PDFs into it", args.input_dir)
        return EXIT_NO_INPUT
    records, _ = run(args.input_dir, args.output_dir, client, run_id)
    sys.stdout.reconfigure(errors="backslashreplace")  # never crash on an unprintable name
    print(format_summary(records))
    return 0
