from decimal import Decimal

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import text

from finsight.analytics.kpi_analysis import (
    _direction,
    build_kpi_outputs,
    load_p3_views,
    write_kpi_outputs,
)
from finsight.database import load_financial_data
from finsight.p3_sql import apply_analytics_views


def test_direction_labels_and_missing_baselines():
    values = pd.Series([12.5, -2.0, 0.0, None, np.nan])

    assert _direction(values).tolist() == ["increasing", "decreasing", "flat", "unavailable", "unavailable"]


@pytest.mark.sec_data
@pytest.mark.postgres
def test_live_p3_views_feed_pandas_outputs_without_recomputing_sql_values(tmp_path, pg_engine, financial_dataset):
    load_financial_data(pg_engine, financial_dataset.facts, financial_dataset.companies)
    apply_analytics_views(pg_engine)
    engine = pg_engine
    if True:
        inputs = load_p3_views(engine)
        outputs = build_kpi_outputs(inputs)
        sample_filter = (
            outputs.tables["company_period_kpis"]["cik"].eq("320193")
            & outputs.tables["company_period_kpis"]["fiscal_year"].eq(2025)
            & outputs.tables["company_period_kpis"]["fiscal_quarter"].eq("Q2")
        )
        sql_kpi = outputs.tables["company_period_kpis"].loc[sample_filter].iloc[0]
        profitability = outputs.tables["profitability_analysis"].loc[sample_filter].iloc[0]
        growth = (
            outputs.tables["growth_analysis"]
            .loc[
                outputs.tables["growth_analysis"]["cik"].eq("320193")
                & outputs.tables["growth_analysis"]["fiscal_year"].eq(2025)
                & outputs.tables["growth_analysis"]["fiscal_quarter"].eq("Q2")
                & outputs.tables["growth_analysis"]["metric_code"].eq("REVENUE")
            ]
            .iloc[0]
        )

        with engine.connect() as connection:
            direct_sql = (
                connection.execute(
                    text("""select revenue, operating_income, net_income,
                               operating_margin_pct, net_margin_pct
                        from company_period_kpi_comparison
                        where cik='320193' and fiscal_year=2025 and fiscal_quarter='Q2'""")
                )
                .mappings()
                .one()
            )
            direct_growth = (
                connection.execute(
                    text("""select qoq_growth_pct,yoy_growth_pct
                        from quarterly_growth_metrics
                        where cik='320193' and fiscal_year=2025 and fiscal_quarter='Q2'
                          and metric_code='REVENUE'""")
                )
                .mappings()
                .one()
            )

        for column in (
            "revenue",
            "operating_income",
            "net_income",
            "operating_margin_pct",
            "net_margin_pct",
        ):
            assert Decimal(str(profitability[column])) == Decimal(str(direct_sql[column]))
        assert Decimal(str(growth["qoq_growth_pct"])) == Decimal(str(direct_growth["qoq_growth_pct"]))
        assert Decimal(str(growth["yoy_growth_pct"])) == Decimal(str(direct_growth["yoy_growth_pct"]))
        assert sql_kpi["period_end"] == profitability["period_end"]

        unavailable = outputs.tables["growth_analysis"][outputs.tables["growth_analysis"]["qoq_growth_pct"].isna()]
        assert not unavailable.empty
        assert unavailable["qoq_direction"].eq("unavailable").all()

        expected_rows = {
            "company_kpi_observations": len(inputs["company_kpi_observations"]),
            "company_period_kpis": len(inputs["company_period_kpis"]),
            "growth_analysis": len(inputs["growth_analysis"]),
            "variance_inputs": len(inputs["variance_inputs"]),
            "annual_trends": len(inputs["annual_trends"]),
            "time_series_inputs": len(inputs["time_series_inputs"]),
        }
        for name, expected in expected_rows.items():
            assert len(outputs.tables[name]) == expected

        write_kpi_outputs(outputs, tmp_path)
        exported = pd.read_csv(tmp_path / "growth_analysis.csv")
        assert len(exported) == len(outputs.tables["growth_analysis"])
        assert {"company", "cik", "period_end", "qoq_growth_pct", "yoy_growth_pct"}.issubset(exported.columns)

        summary_row = (
            outputs.tables["company_kpi_summary"]
            .loc[
                outputs.tables["company_kpi_summary"]["cik"].eq("320193")
                & outputs.tables["company_kpi_summary"]["metric_code"].eq("REVENUE")
            ]
            .iloc[0]
        )
        apple_revenue_history = inputs["company_kpi_observations"].loc[
            inputs["company_kpi_observations"]["cik"].eq("320193")
            & inputs["company_kpi_observations"]["metric_code"].eq("REVENUE")
        ]
        assert summary_row["latest_period_end"] == apple_revenue_history["period_end"].max()
