"""PostgreSQL integration tests for the P3 analytic views (synthetic SEC scenario).

These views use PostgreSQL-only syntax, so they cannot run on SQLite. They guard the date-based
baselines: ordering rows by SEC `fiscal_year` would return a *future* balance as the "previous
quarter" for issuers whose fiscal labels are not monotonic (NVIDIA-shaped calendars).
"""

from datetime import date
from decimal import Decimal

import pandas as pd
import pytest
from sqlalchemy import text

from finsight.analytics.ai_era import build_ai_era_outputs
from finsight.analytics.kpi_analysis import build_kpi_outputs, load_p3_views
from finsight.database import load_financial_data
from finsight.p3_sql import apply_analytics_views
from tests.sec_fixtures import ALPHA_CIK, JANUARY_CIK

pytestmark = pytest.mark.postgres


@pytest.fixture
def loaded_engine(pg_engine, synthetic_dataset):
    load_financial_data(pg_engine, synthetic_dataset.facts, synthetic_dataset.companies)
    apply_analytics_views(pg_engine)
    return pg_engine


def _frame(engine, sql, **params):
    with engine.connect() as connection:
        return pd.read_sql_query(text(sql), connection, params=params)


def _row(frame, period_end):
    rows = frame.loc[pd.to_datetime(frame["period_end"]).dt.date.eq(period_end)]
    assert len(rows) == 1
    return rows.iloc[0]


def test_time_series_never_uses_a_later_period_as_a_baseline(loaded_engine):
    series = _frame(loaded_engine, "SELECT * FROM financial_time_series_inputs")
    series["period_end"] = pd.to_datetime(series["period_end"])
    checked = 0
    for (_cik, _metric), group in series.groupby(["cik", "metric_code"]):
        for row in group.itertuples():
            # Every baseline must be the value of an observation that ended strictly earlier.
            earlier_values = {Decimal(str(value)) for value in group.loc[group["period_end"] < row.period_end, "value"]}
            for baseline in (row.previous_contiguous_quarter_value, row.same_fiscal_quarter_prior_year_value):
                if baseline is not None and not pd.isna(baseline):
                    assert Decimal(str(baseline)) in earlier_values, row
                    checked += 1
    assert checked > 0


def test_time_series_baselines_follow_period_end_for_january_fiscal_year(loaded_engine):
    assets = _frame(
        loaded_engine,
        "SELECT * FROM financial_time_series_inputs WHERE cik = :cik AND metric_code = 'TOTAL_ASSETS'",
        cik=JANUARY_CIK,
    )
    q1_fy2024 = _row(assets, date(2023, 4, 30))
    assert q1_fy2024["previous_contiguous_quarter_value"] == Decimal("4000")  # 2023-01-31, not 2024-01-31
    year_end = _row(assets, date(2024, 1, 31))
    assert year_end["previous_contiguous_quarter_value"] == Decimal("5400")  # 2023-10-31
    assert year_end["same_fiscal_quarter_prior_year_value"] == Decimal("4000")  # 2023-01-31
    q1_fy2025 = _row(assets, date(2024, 4, 30))
    assert q1_fy2025["previous_contiguous_quarter_value"] == Decimal("6500")
    assert q1_fy2025["same_fiscal_quarter_prior_year_value"] == Decimal("4400")
    assert q1_fy2025["prior_observation_count"] == 4
    # mean(4400, 4900, 5400, 6500) = 21200 / 4
    assert Decimal(str(q1_fy2025["prior_four_observation_average"])) == Decimal("5300")


def test_variance_view_uses_actual_dates_and_never_skips_a_missing_quarter(loaded_engine):
    revenue = _frame(
        loaded_engine,
        "SELECT * FROM financial_variance_inputs WHERE cik = :cik AND metric_code = 'REVENUE'",
        cik=ALPHA_CIK,
    )
    q2 = _row(revenue, date(2023, 6, 30))
    assert q2["previous_fiscal_quarter_value"] == Decimal("1000")
    assert q2["change_pct_of_previous_quarter_magnitude"] == Decimal("10.0000")
    q1_next = _row(revenue, date(2024, 3, 31))
    assert pd.isna(q1_next["previous_fiscal_quarter_value"])  # Q4 flow is unavailable: no skipping to Q3
    assert q1_next["same_fiscal_quarter_prior_year_value"] == Decimal("1000")
    assert q1_next["change_pct_of_prior_year_magnitude"] == Decimal("30.0000")


def test_variance_view_matches_python_p6_definitions(loaded_engine):
    """SQL (P3/P4) and Python (P6) must agree on every QoQ/YoY percentage they both produce."""
    p4 = build_kpi_outputs(load_p3_views(loaded_engine)).tables
    p6 = build_ai_era_outputs(
        {"company_kpi_observations": p4["company_kpi_observations"], "company_period_kpis": p4["company_period_kpis"]}
    ).tables["ai_era_growth_analysis"]
    growth = p4["growth_analysis"].copy()
    growth["period_end"] = pd.to_datetime(growth["period_end"]).dt.date
    merged = growth.merge(p6, on=["cik", "period_end", "metric_code"], suffixes=("_sql", "_python"))
    assert len(merged) == len(growth)

    def same(left, right):
        if pd.isna(left) and pd.isna(right):
            return True
        return not (pd.isna(left) or pd.isna(right)) and Decimal(str(left)) == Decimal(str(right))

    for sql_column, python_column in (("qoq_growth_pct", "qoq_change_pct"), ("yoy_growth_pct", "yoy_change_pct")):
        disagreements = merged.loc[
            [not same(a, b) for a, b in zip(merged[sql_column], merged[python_column], strict=True)]
        ]
        assert disagreements.empty, disagreements[["cik", "period_end", "metric_code", sql_column, python_column]]


def test_margins_are_null_without_revenue_and_rounded_to_four_places(loaded_engine):
    kpis = _frame(loaded_engine, "SELECT * FROM company_period_kpi_comparison WHERE cik = :cik", cik=JANUARY_CIK)
    q2 = _row(kpis, date(2023, 7, 31))
    assert pd.isna(q2["operating_margin_pct"])  # conflicting operating income was left unavailable
    assert q2["net_margin_pct"] == Decimal("17.5000")  # 100 * 140 / 800


def test_annual_trends_never_report_a_partial_year_as_complete(loaded_engine):
    annual = _frame(loaded_engine, "SELECT * FROM annual_financial_trends WHERE data_type = 'FLOW'")
    assert not annual["is_complete_fiscal_year_flow"].any()
    assert annual["complete_fiscal_year_flow"].isna().all()
    assert annual["observed_flow_quarters"].max() <= 3


def test_financial_ratios_match_hand_calculations(loaded_engine):
    ratios = _frame(loaded_engine, "SELECT * FROM financial_ratios WHERE cik = :cik", cik=ALPHA_CIK)
    q2 = _row(ratios, date(2023, 6, 30))
    assert _dec(q2["free_cash_flow"]) == Decimal("290")  # 350 OCF - 60 CapEx (both YTD-derived)
    assert _dec(q2["free_cash_flow_margin_pct"]) == Decimal("26.3636")  # 290 / 1100
    assert _dec(q2["r_and_d_intensity_pct"]) == Decimal("9.5455")  # 105 / 1100, half-up
    assert _dec(q2["capex_intensity_pct"]) == Decimal("5.4545")
    assert _dec(q2["liabilities_to_assets_pct"]) == Decimal("59.6154")  # 3100 / 5200
    assert _dec(q2["cash_to_liabilities_ratio"]) == Decimal("0.2742")  # 850 / 3100

    q4 = _row(ratios, date(2023, 12, 31))
    assert _dec(q4["free_cash_flow"]) is None and _dec(q4["r_and_d_intensity_pct"]) is None  # no Q4 flows
    assert _dec(q4["liabilities_to_assets_pct"]) == Decimal("58.9286")  # balances exist at year end

    q1 = _row(ratios, date(2023, 3, 31))
    assert _dec(q1["cash_to_liabilities_ratio"]) is None  # cash fact missing, not treated as zero
    assert len(_frame(loaded_engine, "SELECT * FROM financial_ratios")) == len(
        _frame(loaded_engine, "SELECT * FROM financial_periods")
    )


def _dec(value):
    return None if value is None or pd.isna(value) else Decimal(str(value))
