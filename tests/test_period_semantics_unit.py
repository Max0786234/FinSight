"""Hermetic unit tests for SEC duration classification and YTD derivation guards."""

from decimal import Decimal

import pandas as pd
import pytest

from finsight.profiling.quarterly_semantics import (
    classify_fact_period,
    deduplicate_facts,
    derive_quarter_from_ytd,
)


@pytest.mark.parametrize(
    ("qtrs", "form", "fp", "expected"),
    [
        ("0", "10-Q", "Q2", "instant"),
        ("4", "10-K", "FY", "annual"),
        ("1", "10-Q", "Q3", "standalone_quarter"),
        ("2", "10-Q", "Q2", "year_to_date"),
        ("3", "10-Q", "Q3", "year_to_date"),
        ("2", "10-Q", "Q3", "unsupported"),  # six months inside a Q3 filing is not its YTD
        ("1", "10-K", "FY", "unsupported"),  # quarterly facts in a 10-K are not used
        ("x", "10-Q", "Q1", "unsupported"),
        (None, "10-Q", "Q1", "unsupported"),
    ],
)
def test_classify_fact_period(qtrs, form, fp, expected):
    assert classify_fact_period(qtrs, form, fp) == expected


def _ytd(fp, qtrs, date_token, value, **overrides):
    base = {
        "cik": "1", "fy": "2024", "fp": fp, "form": "10-Q", "qtrs": qtrs, "period": date_token, "ddate": date_token,
        "tag": "NetCashProvidedByUsedInOperatingActivities", "version": "us-gaap/2024", "uom": "USD",
        "segments": None, "coreg": None, "value": value, "adsh": f"adsh-{fp}",
    }  # fmt: skip
    return {**base, **overrides}


def test_q3_derivation_uses_decimal_arithmetic():
    derived = derive_quarter_from_ytd(_ytd("Q3", "3", "20240930", "0.3"), _ytd("Q2", "2", "20240630", "0.1"))
    assert derived["value"] == Decimal("0.2")  # binary floats would give 0.19999999999999998
    assert derived["source_filing"] == "adsh-Q3|adsh-Q2"


@pytest.mark.parametrize(
    ("current_overrides", "previous_overrides", "message"),
    [
        ({}, {"uom": "EUR"}, "uom"),
        ({}, {"version": "us-gaap/2023"}, "version"),
        ({}, {"fy": "2023"}, "fy"),
        ({}, {"cik": "2"}, "cik"),
        ({"segments": "Geo=US"}, {"segments": "Geo=US"}, "unsegmented"),
        ({"ddate": "20240929"}, {}, "Current YTD fact date"),
        ({}, {"ddate": "20241231", "period": "20241231"}, "precede"),
    ],
)
def test_derivation_rejects_incompatible_facts(current_overrides, previous_overrides, message):
    current = _ytd("Q3", "3", "20240930", "900", **current_overrides)
    previous = _ytd("Q2", "2", "20240630", "500", **previous_overrides)
    with pytest.raises(ValueError, match=message):
        derive_quarter_from_ytd(current, previous)


def test_derivation_requires_consecutive_quarters():
    with pytest.raises(ValueError, match="consecutive"):
        derive_quarter_from_ytd(_ytd("Q3", "3", "20240930", "900"), _ytd("Q1", "1", "20240331", "300"))


def test_deduplicate_rejects_conflicting_values_for_one_fact_identity():
    row = {"adsh": "a", "tag": "Assets", "version": "v", "ddate": "20240331", "qtrs": "0", "uom": "USD",
           "segments": None, "coreg": None, "value": "1"}  # fmt: skip
    assert len(deduplicate_facts(pd.DataFrame([row, dict(row)]))) == 1
    with pytest.raises(ValueError, match="Conflicting"):
        deduplicate_facts(pd.DataFrame([row, {**row, "value": "2"}]))
