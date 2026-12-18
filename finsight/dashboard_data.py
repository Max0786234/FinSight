from __future__ import annotations

import json
from collections.abc import Iterable
from datetime import date
from pathlib import Path

import pandas as pd

ANALYTICS_ARTIFACTS = {
    "observations": (
        "company_kpi_observations.csv",
        ("company", "cik", "period_end", "metric_code", "value", "unit"),
    ),
    "period_kpis": (
        "company_period_kpis.csv",
        (
            "company",
            "cik",
            "fiscal_year",
            "fiscal_quarter",
            "period_end",
            "revenue",
            "operating_income",
            "net_income",
            "operating_margin_pct",
            "net_margin_pct",
        ),
    ),
    "company_summary": (
        "company_kpi_summary.csv",
        ("company", "cik", "latest_period_end", "metric_code", "latest_value"),
    ),
    "growth": (
        "growth_analysis.csv",
        ("company", "cik", "period_end", "metric_code", "actual_value", "qoq_growth_pct", "yoy_growth_pct"),
    ),
    "profitability": (
        "profitability_analysis.csv",
        (
            "company",
            "cik",
            "period_end",
            "revenue",
            "operating_income",
            "net_income",
            "operating_margin_pct",
            "net_margin_pct",
        ),
    ),
    "variance": (
        "variance_inputs.csv",
        (
            "company",
            "cik",
            "period_end",
            "metric_code",
            "actual_value",
            "previous_fiscal_quarter_value",
            "variance_from_previous_quarter",
            "change_pct_of_previous_quarter_magnitude",
            "same_fiscal_quarter_prior_year_value",
            "variance_from_prior_year",
            "change_pct_of_prior_year_magnitude",
        ),
    ),
    "cash_flow": (
        "cash_flow_analysis.csv",
        ("company", "cik", "period_end", "metric_code", "actual_value", "unit"),
    ),
    "cash_position": (
        "cash_position_analysis.csv",
        ("company", "cik", "period_end", "metric_code", "value", "unit"),
    ),
    "ai_trajectories": (
        "ai_era_company_trajectories.csv",
        (
            "company",
            "cik",
            "fiscal_year",
            "fiscal_quarter",
            "period_end",
            "revenue",
            "operating_income",
            "net_income",
            "operating_margin_pct",
            "net_margin_pct",
        ),
    ),
    "ai_growth": (
        "ai_era_growth_analysis.csv",
        ("company", "cik", "period_end", "metric_code", "actual_value", "qoq_change_pct", "yoy_change_pct"),
    ),
    "ai_profitability": (
        "ai_era_profitability_analysis.csv",
        (
            "company",
            "cik",
            "period_end",
            "revenue",
            "operating_income",
            "net_income",
            "operating_margin_pct",
            "net_margin_pct",
        ),
    ),
    "ai_summary": (
        "ai_era_cross_company_summary.csv",
        (
            "metric_code",
            "metric_type",
            "observed_values",
            "coverage_pct",
            "median_company_beginning_to_end_change_pct",
            "median_qoq_change_pct",
            "median_yoy_change_pct",
        ),
    ),
}

QUALITY_ARTIFACTS = {
    "company_metric_coverage": (
        "company_metric_coverage.csv",
        ("company", "cik", "metric_code", "expected_periods", "observed_periods", "missing_periods", "coverage_pct"),
    ),
    "quarter_metric_coverage": (
        "quarter_metric_coverage.csv",
        ("fiscal_quarter", "metric_code", "expected_periods", "observed_periods", "missing_periods", "coverage_pct"),
    ),
    "p5_findings": ("p5_findings.csv", ("category", "check", "expected", "observed", "details")),
}


class DashboardDataError(ValueError):
    """An analytics artifact is missing or does not match its expected schema."""


def read_csv_artifact(path: Path, required_columns: Iterable[str]) -> pd.DataFrame:
    if not path.is_file():
        raise DashboardDataError(f"Required dashboard artifact is missing: {path}")

    frame = pd.read_csv(path, dtype={"cik": "string"})
    missing = sorted(set(required_columns).difference(frame.columns))
    if missing:
        raise DashboardDataError(f"Dashboard artifact {path.name} is missing required columns: " + ", ".join(missing))

    for column in ("period_end", "latest_period_end"):
        if column in frame.columns:
            frame[column] = pd.to_datetime(frame[column], errors="raise")
    return frame


def load_dashboard_data(analytics_dir: Path, quality_dir: Path) -> dict[str, object]:
    data: dict[str, object] = {}
    for key, (filename, required_columns) in ANALYTICS_ARTIFACTS.items():
        data[key] = read_csv_artifact(analytics_dir / filename, required_columns)
    for key, (filename, required_columns) in QUALITY_ARTIFACTS.items():
        data[key] = read_csv_artifact(quality_dir / filename, required_columns)

    ratios_path = analytics_dir / "financial_ratios.csv"
    data["ratios"] = read_csv_artifact(ratios_path, ("company", "cik", "period_end")) if ratios_path.is_file() else None

    summary_path = quality_dir / "p5_summary.json"
    if not summary_path.is_file():
        raise DashboardDataError(f"Required dashboard artifact is missing: {summary_path}")
    try:
        data["p5_summary"] = json.loads(summary_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise DashboardDataError(f"Dashboard artifact {summary_path.name} is not valid JSON") from error
    return data


def load_provenance_facts(processed_dir: Path) -> pd.DataFrame | None:
    """P2 normalized facts with their source columns, for the provenance page (optional artifact)."""
    path = processed_dir / "financial_facts.csv"
    if not path.is_file():
        return None
    frame = pd.read_csv(path, dtype=str, keep_default_na=False)
    frame["period_end"] = pd.to_datetime(frame["period_end"], errors="raise")
    return frame


def coverage_summary(data: dict[str, object]) -> dict[str, object]:
    """Headline numbers derived from the loaded artifacts, never typed into the UI."""
    observations = data["observations"]
    p5 = data["p5_summary"]
    counts = p5.get("counts", {})
    return {
        "companies": int(observations["cik"].nunique()),
        "facts": len(observations),
        "periods": int(observations[["cik", "period_end"]].drop_duplicates().shape[0]),
        "metrics": int(observations["metric_code"].nunique()),
        "first_period_end": observations["period_end"].min().date(),
        "last_period_end": observations["period_end"].max().date(),
        "p5_status": p5.get("overall_status", "UNKNOWN"),
        "p5_counts": (
            f"{counts.get('PASS', 0)} pass · {counts.get('EXPECTED SPARSITY', 0)} expected sparsity · "
            f"{counts.get('WARNING', 0)} warnings · {counts.get('FAILURE', 0)} failures"
        ),
    }


def filter_periods(
    frame: pd.DataFrame,
    companies: Iterable[str] | None = None,
    start: date | pd.Timestamp | None = None,
    end: date | pd.Timestamp | None = None,
    date_column: str = "period_end",
) -> pd.DataFrame:
    filtered = frame.copy()
    if companies is not None and "company" in filtered.columns:
        filtered = filtered.loc[filtered["company"].isin(set(companies))]
    if date_column in filtered.columns:
        dates = pd.to_datetime(filtered[date_column], errors="raise")
        filtered[date_column] = dates
        if start is not None:
            filtered = filtered.loc[dates >= pd.Timestamp(start)]
        if end is not None:
            dates = pd.to_datetime(filtered[date_column], errors="raise")
            filtered = filtered.loc[dates <= pd.Timestamp(end)]
        if not filtered.empty:
            filtered = filtered.sort_values(date_column, kind="mergesort")
    return filtered.copy()


def latest_company_period(
    frame: pd.DataFrame,
    company: str,
    start: date | pd.Timestamp | None = None,
    end: date | pd.Timestamp | None = None,
) -> pd.Series | None:
    selected = filter_periods(frame, [company], start, end)
    if selected.empty:
        return None
    return selected.iloc[-1]


def format_financial(value: object) -> str:
    if value is None or pd.isna(value):
        return "Unavailable"
    amount = float(value)
    sign = "-" if amount < 0 else ""
    magnitude = abs(amount)
    for threshold, suffix in ((1_000_000_000_000, "T"), (1_000_000_000, "B"), (1_000_000, "M")):
        if magnitude >= threshold:
            return f"{sign}${magnitude / threshold:,.2f}{suffix}"
    return f"{sign}${magnitude:,.0f}"


def format_percentage(value: object, precision: int = 2) -> str:
    if value is None or pd.isna(value):
        return "Unavailable"
    return f"{float(value):.{precision}f}%"


def period_label(row: pd.Series) -> str:
    fiscal_year = row.get("fiscal_year", "")
    fiscal_quarter = row.get("fiscal_quarter", "")
    period_end = pd.Timestamp(row["period_end"]).date().isoformat()
    return f"FY{fiscal_year} {fiscal_quarter} ({period_end})"
