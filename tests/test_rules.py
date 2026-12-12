"""Unit tests for the rule-based extractors in rules.py."""

import sds_extraction.rules


def test_rules_module_imports() -> None:
    assert sds_extraction.rules.__doc__
