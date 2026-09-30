from __future__ import annotations

from pathlib import Path

from sqlalchemy import inspect

from finsight.database import create_configured_engine


SQL_PATH = Path(__file__).resolve().parents[1] / "sql" / "analytics_views.sql"


def main() -> None:
    statements = [
        statement.strip()
        for statement in SQL_PATH.read_text(encoding="utf-8").split(";")
        if statement.strip()
    ]
    engine = create_configured_engine()
    try:
        with engine.begin() as connection:
            for statement in statements:
                connection.exec_driver_sql(statement)
        views = set(inspect(engine).get_view_names())
        expected = {
            "quarterly_capex",
            "quarterly_rd",
            "company_period_kpi_comparison",
            "financial_variance_inputs",
            "quarterly_growth_metrics",
            "annual_financial_trends",
            "financial_time_series_inputs",
        }
        missing = expected - views
        if missing:
            raise RuntimeError(f"Analytics views were not created: {sorted(missing)}")
        print(f"analytics_views_created={len(expected)}")
        print(f"analytics_views={','.join(sorted(expected))}")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()