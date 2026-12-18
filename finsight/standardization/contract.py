"""Accounting contract checked on the normalized dataset before anything is written to PostgreSQL.

The database constraints guarantee structure (allowed labels, required columns, unique keys). They
cannot express the accounting rules that make a number trustworthy, so those are checked here and a
violation stops the load instead of producing a plausible-looking wrong figure downstream.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any

import pandas as pd

from finsight.standardization.concepts import METRIC_CATALOG

REQUIRED_FACT_COLUMNS = (
    "cik",
    "fiscal_year",
    "fiscal_quarter",
    "period_end",
    "metric",
    "value",
    "unit",
    "source_tag",
    "source_adsh",
    "source_ddate",
    "source_qtrs",
    "calculation_method",
    "data_type",
    "source_value",
)
FACT_KEY = ("cik", "fiscal_year", "fiscal_quarter", "period_end", "metric")
REPORTING_UNIT = "USD"
# calculation_method -> (catalog data_type, SEC qtrs of the source fact)
METHOD_RULES = {
    "reported_instant": ("INSTANT", {0}),
    "reported_standalone": ("FLOW", {1}),
    "ytd_difference": ("FLOW", {2, 3}),
}


class DatasetContractError(ValueError):
    def __init__(self, violations: list[ContractViolation]):
        self.violations = violations
        summary = "; ".join(f"{v.rule}: {v.count}" for v in violations)
        super().__init__(f"Normalized dataset violates the accounting contract ({summary})")


@dataclass(frozen=True)
class ContractViolation:
    rule: str
    count: int
    examples: list[dict[str, Any]]


def check_dataset_contract(
    facts: pd.DataFrame, companies: pd.DataFrame, universe: Mapping[str, str] | None = None
) -> list[ContractViolation]:
    """Return every contract violation (empty list means the dataset may be loaded)."""
    missing_columns = [column for column in REQUIRED_FACT_COLUMNS if column not in facts.columns]
    if missing_columns:
        return [ContractViolation("required_columns", len(missing_columns), [{"missing": missing_columns}])]
    if facts.empty:
        return [ContractViolation("non_empty_dataset", 1, [])]

    violations: list[ContractViolation] = []

    def add(rule: str, mask: pd.Series, columns: list[str] | None = None) -> None:
        count = int(mask.sum())
        if count:
            shown = list(FACT_KEY) + [c for c in (columns or []) if c not in FACT_KEY]
            violations.append(
                ContractViolation(rule, count, facts.loc[mask, shown].head(5).astype(str).to_dict("records"))
            )

    add("required_values_present", facts[list(REQUIRED_FACT_COLUMNS)].isna().any(axis=1))
    add("unique_fact_key", facts.duplicated(list(FACT_KEY), keep=False))
    add("known_metric", ~facts["metric"].isin(list(METRIC_CATALOG)), ["metric"])
    catalog_type = facts["metric"].map({code: kind for code, (kind, _label) in METRIC_CATALOG.items()})
    add("data_type_matches_catalog", catalog_type.notna() & catalog_type.ne(facts["data_type"]), ["data_type"])
    add("reporting_unit_is_usd", facts["unit"].ne(REPORTING_UNIT), ["unit"])
    add("fiscal_quarter_label", ~facts["fiscal_quarter"].isin(["Q1", "Q2", "Q3", "Q4"]), ["fiscal_quarter"])

    company_ciks = set(companies["cik"].astype(str))
    add("cik_has_company_row", ~facts["cik"].astype(str).isin(company_ciks), ["cik"])
    if universe is not None:
        add("cik_in_universe", ~facts["cik"].astype(str).isin(set(universe)), ["cik"])

    method_type = facts["calculation_method"].map({m: kind for m, (kind, _q) in METHOD_RULES.items()})
    add("known_calculation_method", method_type.isna(), ["calculation_method"])
    add(
        "method_matches_data_type",
        method_type.notna() & method_type.ne(facts["data_type"]),
        ["calculation_method", "data_type"],
    )
    qtrs = pd.to_numeric(facts["source_qtrs"], errors="coerce")
    allowed_qtrs = facts["calculation_method"].map({m: q for m, (_k, q) in METHOD_RULES.items()})
    bad_qtrs = pd.Series(
        [isinstance(allowed, set) and q not in allowed for q, allowed in zip(qtrs, allowed_qtrs, strict=True)],
        index=facts.index,
        dtype=bool,
    )
    add("source_period_length_matches_method", bad_qtrs, ["calculation_method", "source_qtrs"])

    derived = facts["calculation_method"].eq("ytd_difference")
    prior_columns = ["prior_source_adsh", "prior_source_ddate", "prior_source_qtrs", "prior_source_value"]
    prior = facts.reindex(columns=prior_columns)
    add("derived_flow_has_prior_ytd", derived & prior.isna().any(axis=1), prior_columns)
    add("reported_fact_has_no_prior_ytd", ~derived & prior.notna().any(axis=1), prior_columns)
    prior_qtrs = pd.to_numeric(prior["prior_source_qtrs"], errors="coerce")
    add(
        "prior_ytd_is_one_quarter_shorter",
        derived & prior_qtrs.notna() & qtrs.sub(prior_qtrs).ne(1),
        ["source_qtrs", "prior_source_qtrs"],
    )

    value = facts["value"].map(_decimal)
    source_value = facts["source_value"].map(_decimal)
    prior_value = prior["prior_source_value"].map(_decimal)
    add("numeric_values", value.isna() | source_value.isna(), ["value", "source_value"])
    expected = pd.Series(
        [
            (current - previous) if is_derived and current is not None and previous is not None else current
            for is_derived, current, previous in zip(derived, source_value, prior_value, strict=True)
        ],
        index=facts.index,
        dtype=object,
    )
    arithmetic_ok = pd.Series(
        [actual is not None and actual == want for actual, want in zip(value, expected, strict=True)],
        index=facts.index,
        dtype=bool,
    )
    add(
        "value_equals_source_arithmetic",
        value.notna() & ~arithmetic_ok,
        ["calculation_method", "value", "source_value", "prior_source_value"],
    )
    return violations


def require_dataset_contract(
    facts: pd.DataFrame, companies: pd.DataFrame, universe: Mapping[str, str] | None = None
) -> None:
    violations = check_dataset_contract(facts, companies, universe)
    if violations:
        raise DatasetContractError(violations)


def _decimal(value: Any) -> Decimal | None:
    if value is None or (not isinstance(value, Decimal) and pd.isna(value)):
        return None
    try:
        return Decimal(str(value))
    except InvalidOperation:
        return None
