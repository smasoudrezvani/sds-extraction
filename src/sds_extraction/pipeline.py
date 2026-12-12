"""Process one SDS document end to end and run the whole input folder."""

import logging

from sds_extraction.pdf_reader import Overlay, clean

logger = logging.getLogger(__name__)

# Which name becomes trade_name when a stamp covers it: "visible" (what a reader sees) or "hidden"
# (the supplier's original text). The other one goes to trade_name_alternative.
PRIMARY_TRADE_NAME = "visible"
WARNING_OVERLAY = "overlay_detected"
WARNING_NO_TRADE_NAME = "trade_name_not_found"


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
