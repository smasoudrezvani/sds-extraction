"""Compare pipeline records with the hand-checked gold file and write an evaluation report.

Usage: uv run python eval/evaluate.py --records output/records.jsonl --gold eval/gold.json
"""

import argparse
import json
import logging
import sys
from pathlib import Path

logger = logging.getLogger(__name__)

FIELDS = ("trade_name", "trade_name_alternative", "revision_date", "hazard_statements")
# Record field -> field in the record's LLM block. example: hazard_statements -> hazard_codes
LLM_FIELDS = {
    "trade_name": "trade_name",
    "revision_date": "revision_date",
    "hazard_statements": "hazard_codes",
}
PLACEHOLDER = "FILL_ME"  # left in gold.json until a value is typed in by hand
NOT_AVAILABLE = "n/a"  # no LLM value for this field or record
NULL_TEXT = "null"
ORDER_NOTE = "same codes, different order"
SMOKE_TEST_LINE = "3 documents = a smoke test, not an accuracy estimate."
DEFAULT_RECORDS = Path("output/records.jsonl")
DEFAULT_GOLD = Path("eval/gold.json")
DEFAULT_REPORT = Path("output/eval_report.md")
EXIT_MISMATCH = 1
EXIT_GOLD_NOT_FILLED = 2
REPORT_HEADER = ("document", "field", "gold", "RULES+OVERLAY", "match", "LLM", "LLM = final")


def has_placeholders(gold: list[dict]) -> bool:
    """True if any gold value is still the placeholder."""
    return any(entry[field] == PLACEHOLDER for entry in gold for field in FIELDS)


def display(value: object) -> str:
    """Show a value in the report: lists joined with ", ", None as null."""
    if value is None:
        return NULL_TEXT
    if isinstance(value, list):
        return ", ".join(value)
    return str(value)


def compare_field(final: object, gold: object) -> tuple[bool, str]:
    """Exact match of a final value with gold; codes as ordered lists, with a note if only order differs."""
    if final == gold:
        return True, ""
    if isinstance(final, list) and isinstance(gold, list) and sorted(final) == sorted(gold):
        return False, ORDER_NOTE
    return False, ""


def llm_value(record: dict | None, field: str) -> object:
    """The LLM's checked value for a field, or "n/a" if there is no LLM value."""
    llm = record.get("llm") if record else None
    if not llm or not llm.get("fields") or field not in LLM_FIELDS:
        return NOT_AVAILABLE
    return llm["fields"][LLM_FIELDS[field]]


def llm_agrees(final: object, llm: object) -> str:
    """Does the LLM value equal the FINAL value (after overlay resolution)?

    Codes are compared as sets; "n/a" without an LLM value. On a stamped document the LLM reads the
    hidden name, so this says "no" where the record's agrees_with_rules (before overlay) says true.
    """
    if llm == NOT_AVAILABLE:
        return NOT_AVAILABLE
    if isinstance(final, list) and isinstance(llm, list):
        return "yes" if set(final) == set(llm) else "no"
    return "yes" if final == llm else "no"


def evaluate_rows(records: dict[str, dict], gold: list[dict]) -> list[dict]:
    """One row per document and field: gold, final value, match, LLM value, agreement."""
    rows = []
    for entry in gold:
        record = records.get(entry["document_id"])
        for field in FIELDS:
            final = record[field] if record else None
            match, note = compare_field(final, entry[field])
            llm = llm_value(record, field)
            rows.append(
                {
                    "document": entry["document_id"],
                    "field": field,
                    "gold": display(entry[field]),
                    "final": display(final) + (f" ({note})" if note else ""),
                    "match": match,
                    "llm": display(llm),
                    "llm_equals_final": llm_agrees(final, llm),
                }
            )
    return rows


def format_report(rows: list[dict]) -> str:
    """Markdown table of all rows, the score line and the fixed smoke-test line."""
    matched = sum(row["match"] for row in rows)
    lines = [
        "| " + " | ".join(REPORT_HEADER) + " |",
        "|" + "---|" * len(REPORT_HEADER),
    ]
    for row in rows:
        cells = (
            row["document"],
            row["field"],
            row["gold"],
            row["final"],
            "yes" if row["match"] else "**no**",
            row["llm"],
            row["llm_equals_final"],
        )
        lines.append("| " + " | ".join(cells) + " |")
    lines += ["", f"{matched} of {len(rows)} fields match.", "", SMOKE_TEST_LINE]
    return "\n".join(lines) + "\n"


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    """Parse --records, --gold and --report."""
    parser = argparse.ArgumentParser(description="Evaluate SDS records against gold values.")
    parser.add_argument("--records", type=Path, default=DEFAULT_RECORDS)
    parser.add_argument("--gold", type=Path, default=DEFAULT_GOLD)
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Print and write the report; exit 1 if any final value differs from gold."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    args = parse_args(argv)
    gold = json.loads(args.gold.read_text(encoding="utf-8"))
    if has_placeholders(gold):
        logger.error(
            "gold file %s still contains %s: fill in every value first", args.gold, PLACEHOLDER
        )
        return EXIT_GOLD_NOT_FILLED
    lines = args.records.read_text(encoding="utf-8").splitlines()
    records = {record["document_id"]: record for record in map(json.loads, lines)}
    rows = evaluate_rows(records, gold)
    report = format_report(rows)
    print(report)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(report, encoding="utf-8")
    logger.info("report written to %s", args.report)
    return 0 if all(row["match"] for row in rows) else EXIT_MISMATCH


if __name__ == "__main__":
    sys.exit(main())
