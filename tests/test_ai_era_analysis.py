from datetime import date
from decimal import Decimal

import pandas as pd

from finsight.analytics.ai_era import build_ai_era_outputs


def _analysis_inputs():
    periods = [
        (2022, "Q3", date(2022, 10, 31), {"REVENUE": "70", "OPERATING_INCOME": "7"}),
        (2023, "Q4", date(2023, 1, 31), {}),
        (2024, "Q1", date(2023, 4, 30), {"REVENUE": "100", "OPERATING_INCOME": "20"}),
        (2024, "Q2", date(2023, 7, 31), {"REVENUE": "110", "OPERATING_INCOME": "22", "CAPEX": "4"}),
        (2024, "Q3", date(2023, 10, 31), {"REVENUE": "120", "OPERATING_INCOME": "24"}),
        (2023, "Q4", date(2024, 1, 31), {}),
        (2025, "Q1", date(2024, 4, 30), {"REVENUE": "150", "OPERATING_INCOME": "36"}),
        (2025, "Q2", date(2024, 7, 31), {"REVENUE": "165", "OPERATING_INCOME": "39.6"}),
    ]
    observations = []
    kpis = []
    for fiscal_year, fiscal_quarter, period_end, amounts in periods:
        common = {
            "company": "NVIDIA CORP",
            "cik": "1045810",
            "fiscal_year": fiscal_year,
            "fiscal_quarter": fiscal_quarter,
            "period_end": period_end,
        }
        observations.append(
            {
                **common,
                "metric_code": "TOTAL_ASSETS",
                "value": "1000",
                "unit": "USD",
                "source_tag": "Assets",
                "taxonomy_version": "us-gaap/2024",
                "source_adsh": f"assets-{period_end}",
                "calculation_method": "reported_instant",
            }
        )
        for metric_code, value in amounts.items():
            observations.append(
                {
                    **common,
                    "metric_code": metric_code,
                    "value": value,
                    "unit": "USD",
                    "source_tag": metric_code,
                    "taxonomy_version": "us-gaap/2024",
                    "source_adsh": f"{metric_code}-{period_end}",
                    "calculation_method": "reported_standalone",
                }
            )
        if fiscal_quarter != "Q4":
            kpis.append(
                {
                    **common,
                    "revenue": amounts.get("REVENUE"),
                    "operating_income": amounts.get("OPERATING_INCOME"),
                    "net_income": None,
                    "operating_margin_pct": {
                        date(2023, 4, 30): "15.1250",
                        date(2023, 7, 31): "16.1250",
                        date(2023, 10, 31): "17.0000",
                        date(2024, 4, 30): "25.1250",
                        date(2024, 7, 31): "26.1250",
                    }.get(period_end),
                    "net_margin_pct": None,
                }
            )

    for fiscal_year, fiscal_quarter, period_end, revenue in [
        (2024, "Q1", date(2023, 4, 30), "500"),
        (2024, "Q2", date(2023, 7, 31), "550"),
    ]:
        common = {
            "company": "TEST COMPANY",
            "cik": "1",
            "fiscal_year": fiscal_year,
            "fiscal_quarter": fiscal_quarter,
            "period_end": period_end,
        }
        observations.extend(
            [
                {
                    **common,
                    "metric_code": "TOTAL_ASSETS",
                    "value": "2000",
                    "unit": "USD",
                    "source_tag": "Assets",
                    "taxonomy_version": "us-gaap/2024",
                    "source_adsh": f"assets-{period_end}",
                    "calculation_method": "reported_instant",
                },
                {
                    **common,
                    "metric_code": "REVENUE",
                    "value": revenue,
                    "unit": "USD",
                    "source_tag": "Revenue",
                    "taxonomy_version": "us-gaap/2024",
                    "source_adsh": f"revenue-{period_end}",
                    "calculation_method": "reported_standalone",
                },
            ]
        )
        kpis.append(
            {
                **common,
                "revenue": revenue,
                "operating_income": None,
                "net_income": None,
                "operating_margin_pct": None,
                "net_margin_pct": None,
            }
        )

    return {
        "company_kpi_observations": pd.DataFrame(observations).sample(
            frac=1, random_state=42
        ),
        "company_period_kpis": pd.DataFrame(kpis).sample(frac=1, random_state=17),
    }


def test_p6_orders_nvidia_by_period_end_and_keeps_comparisons_company_scoped():
    outputs = build_ai_era_outputs(_analysis_inputs()).tables
    growth = outputs["ai_era_growth_analysis"]

    nvidia_q2 = growth.loc[
        growth["cik"].eq("1045810")
        & growth["period_end"].eq(date(2023, 7, 31))
        & growth["metric_code"].eq("REVENUE")
    ].iloc[0]
    nvidia_q1_yoy = growth.loc[
        growth["cik"].eq("1045810")
        & growth["period_end"].eq(date(2024, 4, 30))
        & growth["metric_code"].eq("REVENUE")
    ].iloc[0]
    nvidia_q1_first = growth.loc[
        growth["cik"].eq("1045810")
        & growth["period_end"].eq(date(2023, 4, 30))
        & growth["metric_code"].eq("REVENUE")
    ].iloc[0]
    other_company_q2 = growth.loc[
        growth["cik"].eq("1")
        & growth["period_end"].eq(date(2023, 7, 31))
        & growth["metric_code"].eq("REVENUE")
    ].iloc[0]

    assert nvidia_q2["qoq_change_pct"] == Decimal("10.0000")
    assert nvidia_q2["source_adsh"] == "REVENUE-2023-07-31"
    assert nvidia_q1_yoy["yoy_change_pct"] == Decimal("50.0000")
    assert nvidia_q1_first["qoq_baseline_period_end"] == date(2023, 1, 31)
    assert pd.isna(nvidia_q1_first["qoq_baseline_value"])
    assert pd.isna(nvidia_q1_first["qoq_change"])
    assert other_company_q2["qoq_change_pct"] == Decimal("10.0000")
    assert other_company_q2["qoq_baseline_value"] == Decimal("500")


def test_p6_uses_p4_margins_and_reports_percentage_point_changes():
    outputs = build_ai_era_outputs(_analysis_inputs()).tables
    profitability = outputs["ai_era_profitability_analysis"]
    row = profitability.loc[
        profitability["cik"].eq("1045810")
        & profitability["period_end"].eq(date(2024, 4, 30))
    ].iloc[0]

    assert row["operating_margin_pct"] == Decimal("25.1250")
    assert pd.isna(row["operating_margin_qoq_change_pp"])
    assert row["operating_margin_yoy_change_pp"] == Decimal("10.0000")


def test_p6_preserves_sparse_flows_and_does_not_create_q4_flow_values():
    outputs = build_ai_era_outputs(_analysis_inputs()).tables
    trajectories = outputs["ai_era_company_trajectories"]
    growth = outputs["ai_era_growth_analysis"]
    q4 = trajectories.loc[
        trajectories["cik"].eq("1045810")
        & trajectories["period_end"].eq(date(2024, 1, 31))
    ].iloc[0]
    sparse_capex = growth.loc[
        growth["cik"].eq("1045810")
        & growth["period_end"].eq(date(2023, 7, 31))
        & growth["metric_code"].eq("CAPEX")
    ].iloc[0]

    assert pd.isna(q4["revenue"])
    assert pd.isna(q4["operating_income"])
    assert pd.isna(q4["capex"])
    assert pd.isna(sparse_capex["qoq_change"])
    assert pd.isna(sparse_capex["qoq_change_pct"])


def test_p6_outputs_have_unique_company_period_and_metric_keys():
    outputs = build_ai_era_outputs(_analysis_inputs()).tables
    trajectories = outputs["ai_era_company_trajectories"]
    growth = outputs["ai_era_growth_analysis"]

    assert not trajectories.duplicated(["cik", "period_end"]).any()
    assert not growth.duplicated(["cik", "period_end", "metric_code"]).any()
    assert set(trajectories["cik"]) == {"1045810", "1"}
