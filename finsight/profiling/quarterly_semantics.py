from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal, InvalidOperation
from typing import Any

import pandas as pd

FACT_IDENTITY = ["adsh", "tag", "version", "ddate", "qtrs", "uom", "segments", "coreg"]
FILING_FACT_IDENTITY = [
    "cik",
    "fy",
    "fp",
    "period",
    "tag",
    "version",
    "ddate",
    "qtrs",
    "uom",
    "segments",
    "coreg",
]


def classify_fact_period(qtrs: Any, form: str, fp: str) -> str:
    """Classify SEC NUM duration count against its filing's fiscal period."""
    try:
        duration = int(qtrs)
    except (TypeError, ValueError):
        return "unsupported"

    if duration == 0:
        return "instant"
    if duration == 4:
        return "annual"
    if form not in {"10-Q", "10-Q/A"} or fp not in {"Q1", "Q2", "Q3"}:
        return "unsupported"

    fiscal_quarter = int(fp[1])
    if duration == 1:
        return "standalone_quarter"
    if duration == fiscal_quarter:
        return "year_to_date"
    return "unsupported"


def derive_quarter_from_ytd(current_ytd: Mapping[str, Any], previous_ytd: Mapping[str, Any]) -> dict[str, Any]:
    """Derive Q2 or Q3 only from compatible consecutive YTD facts."""
    current_period_type = classify_fact_period(
        current_ytd.get("qtrs"), str(current_ytd.get("form")), str(current_ytd.get("fp"))
    )
    previous_period_type = classify_fact_period(
        previous_ytd.get("qtrs"), str(previous_ytd.get("form")), str(previous_ytd.get("fp"))
    )
    if current_period_type != "year_to_date":
        raise ValueError("Facts must be consecutive 10-Q YTD periods")

    current_quarter = int(str(current_ytd["fp"])[1])
    previous_quarter = int(str(previous_ytd.get("fp"))[1])
    expected_previous_type = "standalone_quarter" if previous_quarter == 1 else "year_to_date"
    if (
        current_quarter not in {2, 3}
        or previous_quarter != current_quarter - 1
        or int(previous_ytd["qtrs"]) != current_quarter - 1
        or previous_period_type != expected_previous_type
    ):
        raise ValueError("Facts must be consecutive quarters in the same fiscal year")

    matching_fields = ("cik", "fy", "tag", "version", "uom", "segments", "coreg")
    for field in matching_fields:
        if _token(current_ytd.get(field)) != _token(previous_ytd.get(field)):
            raise ValueError(f"YTD facts do not match on {field}")

    if _token(current_ytd.get("segments")) or _token(current_ytd.get("coreg")):
        raise ValueError("Only unsegmented registrant facts can be standardized")
    if _date_token(current_ytd.get("period")) != _date_token(current_ytd.get("ddate")):
        raise ValueError("Current YTD fact date must match its filing period")
    if _date_token(previous_ytd.get("period")) != _date_token(previous_ytd.get("ddate")):
        raise ValueError("Previous YTD fact date must match its filing period")
    if _date_token(previous_ytd.get("ddate")) >= _date_token(current_ytd.get("ddate")):
        raise ValueError("Previous YTD fact must precede the current YTD fact")

    try:
        value = Decimal(str(current_ytd["value"])) - Decimal(str(previous_ytd["value"]))
    except (KeyError, InvalidOperation) as error:
        raise ValueError("YTD facts must have numeric values") from error

    return {
        "value": value,
        "unit": current_ytd["uom"],
        "source_tag": current_ytd["tag"],
        "source_filing": f"{current_ytd['adsh']}|{previous_ytd['adsh']}",
        "calculation_method": "ytd_difference",
    }


def deduplicate_facts(facts: pd.DataFrame) -> pd.DataFrame:
    """Collapse repeated facts in a filing; reject conflicting values."""
    required = set(FACT_IDENTITY + ["value"])
    missing = required.difference(facts.columns)
    if missing:
        raise ValueError(f"Fact data is missing columns: {', '.join(sorted(missing))}")

    conflicts = facts.groupby(FACT_IDENTITY, dropna=False, sort=False)["value"].nunique(dropna=False)
    if (conflicts > 1).any():
        raise ValueError("Conflicting values share the same SEC fact identity")
    return facts.drop_duplicates(subset=FACT_IDENTITY, keep="first").copy()


def select_latest_filing_facts(facts: pd.DataFrame) -> pd.DataFrame:
    """Keep the latest filing for a repeated fact in the same fiscal period."""
    required = set(FILING_FACT_IDENTITY + ["filed", "adsh", "value"])
    missing = required.difference(facts.columns)
    if missing:
        raise ValueError(f"Filing fact data is missing columns: {', '.join(sorted(missing))}")

    clean = deduplicate_facts(facts)
    return (
        clean.sort_values(["filed", "adsh"], kind="stable")
        .drop_duplicates(subset=FILING_FACT_IDENTITY, keep="last")
        .copy()
    )


def _token(value: Any) -> str:
    if value is None or pd.isna(value):
        return ""
    token = str(value).strip()
    if token.endswith(".0") and token[:-2].isdigit():
        return token[:-2]
    return token


def _date_token(value: Any) -> str:
    token = _token(value)
    if len(token) != 8 or not token.isdigit():
        raise ValueError(f"Expected SEC date in YYYYMMDD format, got {value!r}")
    return token
