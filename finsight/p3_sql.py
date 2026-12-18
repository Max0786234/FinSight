from __future__ import annotations

from pathlib import Path

from sqlalchemy import inspect
from sqlalchemy.engine import Engine

from finsight.database import create_configured_engine, split_sql_statements
from finsight.settings import get_settings

SQL_PATH = Path(__file__).resolve().parents[1] / "sql" / "analytics_views.sql"
ANALYTICS_VIEWS = (
    "quarterly_capex",
    "quarterly_rd",
    "company_period_kpi_comparison",
    "financial_variance_inputs",
    "quarterly_growth_metrics",
    "annual_financial_trends",
    "financial_time_series_inputs",
    "financial_ratios",
)


def apply_analytics_views(engine: Engine) -> list[str]:
    """Create or replace the P3 analytic views in one transaction and verify they exist."""
    statements = split_sql_statements(SQL_PATH.read_text(encoding="utf-8"))
    with engine.begin() as connection:
        for statement in statements:
            connection.exec_driver_sql(statement)
    views = set(inspect(engine).get_view_names())
    missing = set(ANALYTICS_VIEWS) - views
    if missing:
        raise RuntimeError(f"Analytics views were not created: {sorted(missing)}")
    return list(ANALYTICS_VIEWS)


def main() -> None:
    engine = create_configured_engine(get_settings())
    try:
        created = apply_analytics_views(engine)
        print(f"analytics_views_created={len(created)}")
        print(f"analytics_views={','.join(sorted(created))}")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
