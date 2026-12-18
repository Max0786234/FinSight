from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
from sqlalchemy import text
from sqlalchemy.engine import Engine

from finsight.io import atomic_write_csv

P3_VIEW_QUERIES = {
    "company_period_kpis": "company_period_kpi_comparison",
    "company_kpi_observations": "company_period_financial_metrics",
    "growth_analysis": "quarterly_growth_metrics",
    "variance_inputs": "financial_variance_inputs",
    "annual_trends": "annual_financial_trends",
    "time_series_inputs": "financial_time_series_inputs",
    "balance_sheet_inputs": "assets_liabilities_cash",
    "financial_ratios": "financial_ratios",
}

# SQL views have no inherent row order; without an explicit ORDER BY the CSV order depends on the
# query plan and can change between runs or PostgreSQL versions. Each key below is unique per row.
P3_VIEW_ORDER = {
    "company_period_kpis": "cik, period_end",
    "company_kpi_observations": "cik, period_end, metric_code, unit",
    "growth_analysis": "cik, period_end, metric_code, unit",
    "variance_inputs": "cik, period_end, metric_code, unit",
    "annual_trends": "cik, fiscal_year, metric_code, unit",
    "time_series_inputs": "cik, period_end, metric_code, unit",
    "balance_sheet_inputs": "cik, period_end, metric_code, unit",
    "financial_ratios": "cik, period_end",
}

PERIOD_KEYS = ["company", "cik", "fiscal_year", "fiscal_quarter", "period_end"]
CORE_GROWTH_METRICS = ("REVENUE", "OPERATING_INCOME", "NET_INCOME")
CASH_FLOW_METRICS = ("OPERATING_CASH_FLOW", "CAPEX", "R_AND_D")


@dataclass(frozen=True)
class KPIAnalysisOutputs:
    tables: Mapping[str, pd.DataFrame]


def load_p3_views(engine: Engine) -> dict[str, pd.DataFrame]:
    """Read verified P3 SQL views without recalculating their financial values."""
    with engine.connect() as connection:
        return {
            output_name: pd.read_sql_query(
                text(f"SELECT * FROM {view_name} ORDER BY {P3_VIEW_ORDER[output_name]}"), connection
            )
            for output_name, view_name in P3_VIEW_QUERIES.items()
        }


def build_kpi_outputs(inputs: Mapping[str, pd.DataFrame]) -> KPIAnalysisOutputs:
    missing = set(P3_VIEW_QUERIES).difference(inputs)
    if missing:
        raise ValueError(f"Missing P3 input frames: {', '.join(sorted(missing))}")

    observations = inputs["company_kpi_observations"].copy()
    company_period_kpis = inputs["company_period_kpis"].copy()
    growth = inputs["growth_analysis"].copy()
    variance = inputs["variance_inputs"].copy()

    growth["qoq_direction"] = _direction(growth["qoq_growth_pct"])
    growth["yoy_direction"] = _direction(growth["yoy_growth_pct"])

    profitability = company_period_kpis.copy()
    for metric in CORE_GROWTH_METRICS:
        metric_growth = growth.loc[growth["metric_code"].eq(metric)]
        growth_columns = metric_growth[
            PERIOD_KEYS + ["qoq_growth_pct", "yoy_growth_pct", "qoq_direction", "yoy_direction"]
        ].rename(
            columns={
                "qoq_growth_pct": f"{metric.lower()}_qoq_growth_pct",
                "yoy_growth_pct": f"{metric.lower()}_yoy_growth_pct",
                "qoq_direction": f"{metric.lower()}_qoq_direction",
                "yoy_direction": f"{metric.lower()}_yoy_direction",
            }
        )
        profitability = profitability.merge(growth_columns, on=PERIOD_KEYS, how="left", validate="one_to_one")

        metric_variance = variance.loc[
            variance["metric_code"].eq(metric),
            PERIOD_KEYS + ["variance_from_previous_quarter", "variance_from_prior_year"],
        ].rename(
            columns={
                "variance_from_previous_quarter": f"{metric.lower()}_qoq_variance",
                "variance_from_prior_year": f"{metric.lower()}_yoy_variance",
            }
        )
        profitability = profitability.merge(metric_variance, on=PERIOD_KEYS, how="left", validate="one_to_one")

    cash_flow = variance.loc[variance["metric_code"].isin(CASH_FLOW_METRICS)].copy()
    cash_flow["qoq_direction"] = _direction(cash_flow["change_pct_of_previous_quarter_magnitude"])
    cash_flow["yoy_direction"] = _direction(cash_flow["change_pct_of_prior_year_magnitude"])

    cash_position = inputs["balance_sheet_inputs"].loc[inputs["balance_sheet_inputs"]["metric_code"].eq("CASH")].copy()

    summary_order = observations.sort_values(["period_end", "fiscal_year", "fiscal_quarter"], kind="stable")
    latest_summary = summary_order.drop_duplicates(["cik", "metric_code"], keep="last").rename(
        columns={"period_end": "latest_period_end", "value": "latest_value"}
    )

    return KPIAnalysisOutputs(
        tables={
            "company_kpi_observations": observations,
            "company_period_kpis": company_period_kpis,
            "company_kpi_summary": latest_summary,
            "growth_analysis": growth,
            "profitability_analysis": profitability,
            "cash_flow_analysis": cash_flow,
            "cash_position_analysis": cash_position,
            "annual_trends": inputs["annual_trends"].copy(),
            "variance_inputs": variance,
            "time_series_inputs": inputs["time_series_inputs"].copy(),
            "financial_ratios": inputs["financial_ratios"].copy(),
        }
    )


def write_kpi_outputs(outputs: KPIAnalysisOutputs, output_dir: str | Path) -> None:
    target = Path(output_dir)
    for name, frame in outputs.tables.items():
        atomic_write_csv(frame, target / f"{name}.csv")


def _direction(values: pd.Series) -> pd.Series:
    numeric = pd.to_numeric(values, errors="coerce")
    labels = np.select(
        [numeric.gt(0), numeric.lt(0), numeric.eq(0)],
        ["increasing", "decreasing", "flat"],
        default="unavailable",
    )
    return pd.Series(labels, index=values.index, dtype="string")
