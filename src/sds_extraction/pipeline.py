"""Process one SDS document end to end and run the whole input folder."""

import logging

from sds_extraction.pdf_reader import Overlay, clean
from sds_extraction.schema import Status

logger = logging.getLogger(__name__)

# Which name becomes trade_name when a stamp covers it: "visible" (what a reader sees) or "hidden"
# (the supplier's original text). The other one goes to trade_name_alternative.
PRIMARY_TRADE_NAME = "visible"
WARNING_OVERLAY = "overlay_detected"
WARNING_NO_TRADE_NAME = "trade_name_not_found"
# Warnings that are information only and do not send a record to review.
# example: a mixture with no hazard codes in 2.2 is a normal, correct result.
INFO_ONLY_WARNINGS = ("no_hazard_codes_in_2_2",)


def resolve_trade_name(
    rule_value: str | None, overlays: list[Overlay]
) -> tuple[str | None, str | None, list[str]]:
    """Decide trade_name and trade_name_alternative when a white box may cover the name.

    An overlay is the trade-name stamp if its hidden or visible text equals the rule value
    (whitespace normalised). Other overlays (page numbers, footers) are only logged.

    Args:
        rule_value: Trade name found by the rule in section 1.1, or None.
        overlays: Covered texts found on the page.

    Returns:
        (trade_name, trade_name_alternative, warnings).
    """
    if rule_value is None:
        return None, None, [WARNING_NO_TRADE_NAME]
    for overlay in overlays:
        if clean(rule_value) in (overlay.hidden_text, overlay.visible_text):
            names = {"visible": overlay.visible_text, "hidden": overlay.hidden_text}
            primary = names.pop(PRIMARY_TRADE_NAME)
            (other,) = names.values()
            if not primary:  # nothing painted on top: the other text is the only name
                return other, None, [WARNING_OVERLAY]
            return primary, other, [WARNING_OVERLAY]
        logger.debug(
            "step=trade_name unrelated overlay hidden=%r visible=%r",
            overlay.hidden_text,
            overlay.visible_text,
        )
    return rule_value, None, []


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
