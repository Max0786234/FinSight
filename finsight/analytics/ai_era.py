from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from typing import Mapping

import pandas as pd


AI_ERA_START = date(2023, 1, 1)
AI_ERA_END = date(2026, 6, 30)
MIN_QUARTER_GAP_DAYS = 70
MAX_QUARTER_GAP_DAYS = 110
MIN_YEAR_GAP_DAYS = 330
MAX_YEAR_GAP_DAYS = 400
PERCENT_QUANTUM = Decimal("0.0001")

PERIOD_COLUMNS = ["company", "cik", "fiscal_year", "fiscal_quarter", "period_end"]
FLOW_METRICS = {
    "REVENUE": "revenue",
    "OPERATING_INCOME": "operating_income",
    "NET_INCOME": "net_income",
    "OPERATING_CASH_FLOW": "operating_cash_flow",
    "CAPEX": "capex",
    "R_AND_D": "r_and_d",
}
MARGIN_METRICS = {
    "OPERATING_MARGIN_PCT": "operating_margin_pct",
    "NET_MARGIN_PCT": "net_margin_pct",
}
ANALYSIS_METRICS = {**FLOW_METRICS, **MARGIN_METRICS}
SOURCE_COLUMNS = [
    "source_adsh",
    "source_tag",
    "taxonomy_version",
    "calculation_method",
    "unit",
]
GROWTH_COLUMNS = [
    *PERIOD_COLUMNS,
    "metric_code",
    "metric_type",
    "actual_value",
    "unit",
    "change_unit",
    "source_adsh",
    "source_tag",
    "taxonomy_version",
    "calculation_method",
    "numerator_source_adsh",
    "denominator_source_adsh",
    "qoq_baseline_period_end",
    "qoq_baseline_value",
    "qoq_change",
    "qoq_change_pct",
    "qoq_change_pp",
    "yoy_baseline_period_end",
    "yoy_baseline_value",
    "yoy_change",
    "yoy_change_pct",
    "yoy_change_pp",
]


@dataclass(frozen=True)
class AIEraAnalysisOutputs:
    tables: Mapping[str, pd.DataFrame]


def load_p4_inputs(input_dir: str | Path) -> dict[str, pd.DataFrame]:
    """Load only the verified P4 actual observations and SQL-computed margins."""
    root = Path(input_dir)
    observations = pd.read_csv(
        root / "company_kpi_observations.csv",
        dtype={"cik": "string", "value": "string"},
        parse_dates=["period_end"],
    )
    period_kpis = pd.read_csv(
        root / "company_period_kpis.csv",
        dtype={
            "cik": "string",
            "operating_margin_pct": "string",
            "net_margin_pct": "string",
        },
        parse_dates=["period_end"],
    )
    return {
        "company_kpi_observations": observations,
        "company_period_kpis": period_kpis,
    }


def build_ai_era_outputs(inputs: Mapping[str, pd.DataFrame]) -> AIEraAnalysisOutputs:
    missing = {"company_kpi_observations", "company_period_kpis"}.difference(inputs)
    if missing:
        raise ValueError(f"Missing P4 input frames: {', '.join(sorted(missing))}")

    observations, period_kpis = _normalize_inputs(
        inputs["company_kpi_observations"], inputs["company_period_kpis"]
    )
    periods = pd.concat(
        [observations[PERIOD_COLUMNS], period_kpis[PERIOD_COLUMNS]],
        ignore_index=True,
    ).drop_duplicates(PERIOD_COLUMNS)
    _validate_period_keys(periods, observations, period_kpis)
    panel = _build_panel(periods, observations, period_kpis)
    in_window = panel.loc[
        panel["period_end"].map(lambda value: AI_ERA_START <= value <= AI_ERA_END)
    ].copy()
    if in_window.empty:
        raise ValueError("No P4 company periods fall inside the P6 observation window")

    trajectories = in_window.sort_values(["cik", "period_end"], kind="mergesort").reset_index(drop=True)
    growth = _build_growth_analysis(panel)
    profitability = _build_profitability_analysis(trajectories, growth)
    cross_company = _build_cross_company_summary(trajectories, growth)
    return AIEraAnalysisOutputs(
        tables={
            "ai_era_company_trajectories": trajectories,
            "ai_era_growth_analysis": growth,
            "ai_era_profitability_analysis": profitability,
            "ai_era_cross_company_summary": cross_company,
        }
    )


def write_ai_era_outputs(outputs: AIEraAnalysisOutputs, output_dir: str | Path) -> None:
    target = Path(output_dir)
    target.mkdir(parents=True, exist_ok=True)
    for name, frame in outputs.tables.items():
        frame.to_csv(target / f"{name}.csv", index=False)


def _normalize_inputs(
    observations: pd.DataFrame, period_kpis: pd.DataFrame
) -> tuple[pd.DataFrame, pd.DataFrame]:
    observation_columns = {
        *PERIOD_COLUMNS,
        "metric_code",
        "value",
        *SOURCE_COLUMNS,
    }
    kpi_columns = {*PERIOD_COLUMNS, *MARGIN_METRICS.values()}
    missing_observations = observation_columns.difference(observations.columns)
    missing_kpis = kpi_columns.difference(period_kpis.columns)
    if missing_observations:
        raise ValueError(
            "P4 observations are missing columns: "
            + ", ".join(sorted(missing_observations))
        )
    if missing_kpis:
        raise ValueError(
            "P4 period KPIs are missing columns: " + ", ".join(sorted(missing_kpis))
        )

    observations = observations.copy()
    period_kpis = period_kpis.copy()
    for frame in (observations, period_kpis):
        frame["cik"] = frame["cik"].astype("string").str.strip()
        frame["company"] = frame["company"].astype("string").str.strip()
        frame["fiscal_year"] = pd.to_numeric(frame["fiscal_year"], errors="raise").astype(int)
        frame["fiscal_quarter"] = frame["fiscal_quarter"].astype("string").str.strip()
        frame["period_end"] = pd.to_datetime(frame["period_end"], errors="raise").dt.date

    observations["metric_code"] = observations["metric_code"].astype("string").str.strip()
    observations["value"] = observations["value"].map(_as_decimal)
    for column in MARGIN_METRICS.values():
        period_kpis[column] = period_kpis[column].map(_as_decimal)

    fact_key = [*PERIOD_COLUMNS, "metric_code"]
    if observations.duplicated(fact_key).any():
        raise ValueError("P4 observations contain duplicate company-period-metric keys")
    if period_kpis.duplicated(PERIOD_COLUMNS).any():
        raise ValueError("P4 period KPIs contain duplicate company-period keys")
    return observations, period_kpis


def _validate_period_keys(
    periods: pd.DataFrame,
    observations: pd.DataFrame,
    period_kpis: pd.DataFrame,
) -> None:
    if periods.duplicated(["cik", "period_end"]).any():
        raise ValueError("P4 inputs contain multiple fiscal periods for one company period_end")
    if observations.groupby("cik")["company"].nunique().gt(1).any():
        raise ValueError("A CIK maps to multiple company names in P4 observations")
    if period_kpis.groupby("cik")["company"].nunique().gt(1).any():
        raise ValueError("A CIK maps to multiple company names in P4 period KPIs")
    period_keys = set(map(tuple, periods[PERIOD_COLUMNS].itertuples(index=False, name=None)))
    unmatched_kpis = [
        key
        for key in period_kpis[PERIOD_COLUMNS].itertuples(index=False, name=None)
        if key not in period_keys
    ]
    if unmatched_kpis:
        raise ValueError("P4 period KPIs contain periods absent from P4 observations")


def _build_panel(
    periods: pd.DataFrame,
    observations: pd.DataFrame,
    period_kpis: pd.DataFrame,
) -> pd.DataFrame:
    panel = periods.merge(
        period_kpis[PERIOD_COLUMNS + list(MARGIN_METRICS.values())],
        on=PERIOD_COLUMNS,
        how="left",
        validate="one_to_one",
    )
    for metric_code, output_column in FLOW_METRICS.items():
        selected = observations.loc[
            observations["metric_code"].eq(metric_code),
            PERIOD_COLUMNS + ["value", *SOURCE_COLUMNS],
        ].rename(
            columns={
                "value": output_column,
                **{
                    source_column: f"{output_column}_{source_column}"
                    for source_column in SOURCE_COLUMNS
                },
            }
        )
        panel = panel.merge(
            selected,
            on=PERIOD_COLUMNS,
            how="left",
            validate="one_to_one",
        )
    for column in [*FLOW_METRICS.values(), *MARGIN_METRICS.values()]:
        panel[column] = panel[column].map(_as_decimal)
    return panel


def _build_growth_analysis(panel: pd.DataFrame) -> pd.DataFrame:
    records = []
    ordered = panel.sort_values(["cik", "period_end"], kind="mergesort")
    for _cik, company_periods in ordered.groupby("cik", sort=False):
        rows = company_periods.to_dict(orient="records")
        for metric_code, value_column in ANALYSIS_METRICS.items():
            metric_type = "FLOW" if metric_code in FLOW_METRICS else "MARGIN"
            for position, row in enumerate(rows):
                if not AI_ERA_START <= row["period_end"] <= AI_ERA_END:
                    continue
                actual = row[value_column]
                qoq_baseline = _quarter_baseline(rows, position, value_column)
                yoy_baseline = _year_baseline(rows, position, value_column)
                qoq = _change_values(actual, qoq_baseline, metric_type)
                yoy = _change_values(actual, yoy_baseline, metric_type)
                source_prefix = FLOW_METRICS.get(metric_code)
                is_margin = metric_type == "MARGIN"
                numerator_prefix = (
                    "operating_income"
                    if metric_code == "OPERATING_MARGIN_PCT"
                    else "net_income"
                )
                records.append(
                    {
                        **{column: row[column] for column in PERIOD_COLUMNS},
                        "metric_code": metric_code,
                        "metric_type": metric_type,
                        "actual_value": actual,
                        "unit": (
                            "percentage"
                            if is_margin
                            else row.get(f"{source_prefix}_unit")
                        ),
                        "change_unit": (
                            "percentage_points"
                            if is_margin
                            else row.get(f"{source_prefix}_unit")
                        ),
                        "source_adsh": (
                            None if is_margin else row.get(f"{source_prefix}_source_adsh")
                        ),
                        "source_tag": (
                            None if is_margin else row.get(f"{source_prefix}_source_tag")
                        ),
                        "taxonomy_version": (
                            None if is_margin else row.get(f"{source_prefix}_taxonomy_version")
                        ),
                        "calculation_method": (
                            None if is_margin else row.get(f"{source_prefix}_calculation_method")
                        ),
                        "numerator_source_adsh": (
                            row.get(f"{numerator_prefix}_source_adsh") if is_margin else None
                        ),
                        "denominator_source_adsh": (
                            row.get("revenue_source_adsh") if is_margin else None
                        ),
                        "qoq_baseline_period_end": qoq_baseline[0],
                        "qoq_baseline_value": qoq_baseline[1],
                        "qoq_change": qoq[0],
                        "qoq_change_pct": qoq[1],
                        "qoq_change_pp": qoq[2],
                        "yoy_baseline_period_end": yoy_baseline[0],
                        "yoy_baseline_value": yoy_baseline[1],
                        "yoy_change": yoy[0],
                        "yoy_change_pct": yoy[1],
                        "yoy_change_pp": yoy[2],
                    }
                )
    return pd.DataFrame.from_records(records, columns=GROWTH_COLUMNS).sort_values(
        ["cik", "period_end", "metric_code"], kind="mergesort"
    ).reset_index(drop=True)


def _quarter_baseline(
    rows: list[dict[str, object]], position: int, value_column: str
) -> tuple[date | None, Decimal | None]:
    if position == 0:
        return None, None
    current = rows[position]
    previous = rows[position - 1]
    gap = (current["period_end"] - previous["period_end"]).days
    if MIN_QUARTER_GAP_DAYS <= gap <= MAX_QUARTER_GAP_DAYS:
        return previous["period_end"], previous.get(value_column)
    return None, None


def _year_baseline(
    rows: list[dict[str, object]], position: int, value_column: str
) -> tuple[date | None, Decimal | None]:
    current = rows[position]
    for previous in reversed(rows[:position]):
        gap = (current["period_end"] - previous["period_end"]).days
        if (
            previous["fiscal_quarter"] == current["fiscal_quarter"]
            and MIN_YEAR_GAP_DAYS <= gap <= MAX_YEAR_GAP_DAYS
        ):
            return previous["period_end"], previous.get(value_column)
    return None, None


def _change_values(
    current: Decimal | None,
    baseline: tuple[date | None, Decimal | None],
    metric_type: str,
) -> tuple[Decimal | None, Decimal | None, Decimal | None]:
    baseline_value = baseline[1]
    if current is None or baseline_value is None:
        return None, None, None
    change = current - baseline_value
    if metric_type == "MARGIN":
        return change, None, change
    percentage = None
    if baseline_value != 0:
        percentage = _quantize(change * Decimal(100) / abs(baseline_value))
    return change, percentage, None


def _build_profitability_analysis(
    trajectories: pd.DataFrame, growth: pd.DataFrame
) -> pd.DataFrame:
    keys = PERIOD_COLUMNS
    profitability_columns = [
        "revenue",
        "operating_income",
        "net_income",
        "operating_margin_pct",
        "net_margin_pct",
    ]
    profitability = trajectories[keys + profitability_columns].copy()
    for metric_code, output_column in {
        "REVENUE": "revenue",
        "OPERATING_INCOME": "operating_income",
        "NET_INCOME": "net_income",
    }.items():
        columns = _comparison_output_columns(output_column, "pct")
        source = growth.loc[growth["metric_code"].eq(metric_code), keys + [
            "qoq_change", "qoq_change_pct", "yoy_change", "yoy_change_pct"
        ]].rename(columns=columns)
        profitability = profitability.merge(
            source, on=keys, how="left", validate="one_to_one"
        )
    for metric_code, output_column in MARGIN_METRICS.items():
        columns = _comparison_output_columns(output_column.removesuffix("_pct"), "pp")
        source = growth.loc[growth["metric_code"].eq(metric_code), keys + [
            "qoq_change_pp", "yoy_change_pp"
        ]].rename(columns=columns)
        profitability = profitability.merge(
            source, on=keys, how="left", validate="one_to_one"
        )
    return profitability.sort_values(["cik", "period_end"], kind="mergesort").reset_index(drop=True)


def _comparison_output_columns(prefix: str, suffix: str) -> dict[str, str]:
    return {
        "qoq_change": f"{prefix}_qoq_change",
        "qoq_change_pct": f"{prefix}_qoq_change_pct",
        "yoy_change": f"{prefix}_yoy_change",
        "yoy_change_pct": f"{prefix}_yoy_change_pct",
        "qoq_change_pp": f"{prefix}_qoq_change_pp",
        "yoy_change_pp": f"{prefix}_yoy_change_pp",
    }


def _build_cross_company_summary(
    trajectories: pd.DataFrame, growth: pd.DataFrame
) -> pd.DataFrame:
    period_cells = len(trajectories)
    company_count = trajectories["cik"].nunique()
    records = []
    for metric_code, value_column in ANALYSIS_METRICS.items():
        metric_rows = growth.loc[growth["metric_code"].eq(metric_code)]
        observed = metric_rows.loc[metric_rows["actual_value"].notna()]
        endpoint_pct: list[Decimal] = []
        endpoint_pp: list[Decimal] = []
        for _cik, group in observed.groupby("cik", sort=False):
            ordered = group.sort_values("period_end", kind="mergesort")
            first = ordered.iloc[0]["actual_value"]
            last = ordered.iloc[-1]["actual_value"]
            change = last - first
            if metric_code in FLOW_METRICS:
                if first != 0:
                    endpoint_pct.append(_quantize(change * Decimal(100) / abs(first)))
            else:
                endpoint_pp.append(change)

        is_margin = metric_code in MARGIN_METRICS
        records.append(
            {
                "metric_code": metric_code,
                "metric_type": "MARGIN" if is_margin else "FLOW",
                "companies_in_universe": company_count,
                "companies_with_observations": observed["cik"].nunique(),
                "companies_with_comparable_endpoints": len(endpoint_pp if is_margin else endpoint_pct),
                "period_cells": period_cells,
                "observed_values": len(observed),
                "coverage_pct": _quantize(
                    Decimal(len(observed) * 100) / Decimal(period_cells)
                ),
                "median_company_beginning_to_end_change_pct": (
                    None if is_margin else _median_decimal(endpoint_pct)
                ),
                "median_company_beginning_to_end_change_pp": (
                    _median_decimal(endpoint_pp) if is_margin else None
                ),
                "median_qoq_change_pct": (
                    None
                    if is_margin
                    else _median_decimal(metric_rows["qoq_change_pct"].dropna().tolist())
                ),
                "median_qoq_change_pp": (
                    _median_decimal(metric_rows["qoq_change_pp"].dropna().tolist())
                    if is_margin
                    else None
                ),
                "median_yoy_change_pct": (
                    None
                    if is_margin
                    else _median_decimal(metric_rows["yoy_change_pct"].dropna().tolist())
                ),
                "median_yoy_change_pp": (
                    _median_decimal(metric_rows["yoy_change_pp"].dropna().tolist())
                    if is_margin
                    else None
                ),
            }
        )
    return pd.DataFrame.from_records(records)


def _as_decimal(value: object) -> Decimal | None:
    if value is None or pd.isna(value):
        return None
    try:
        return Decimal(str(value).strip())
    except (InvalidOperation, ValueError) as error:
        raise ValueError(f"Expected a numeric P4 value, got {value!r}") from error


def _quantize(value: Decimal) -> Decimal:
    return value.quantize(PERCENT_QUANTUM, rounding=ROUND_HALF_UP)


def _median_decimal(values: list[Decimal]) -> Decimal | None:
    if not values:
        return None
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return _quantize(ordered[middle])
    return _quantize((ordered[middle - 1] + ordered[middle]) / Decimal(2))