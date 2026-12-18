"""Read-only data access for the API: parameterised SQL over the FinSight schema and P3 views.

Every query binds user input as parameters (never string formatting) and returns plain dicts, so
the service layer and the HTTP layer never see SQLAlchemy objects.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Engine


class FinancialRepository:
    def __init__(self, engine: Engine):
        self.engine = engine

    def _all(self, sql: str, **params: Any) -> list[dict[str, Any]]:
        with self.engine.connect() as connection:
            return [dict(row._mapping) for row in connection.execute(text(sql), params)]

    def ping(self) -> None:
        with self.engine.connect() as connection:
            connection.execute(text("SELECT 1"))

    def companies(self) -> list[dict[str, Any]]:
        return self._all(
            """SELECT c.cik, c.company,
                      COUNT(p.id) AS period_count,
                      MIN(p.period_end) AS first_period_end,
                      MAX(p.period_end) AS last_period_end
               FROM companies c
               LEFT JOIN financial_periods p ON p.cik = c.cik
               GROUP BY c.cik, c.company
               ORDER BY c.company"""
        )

    def company(self, cik: str) -> dict[str, Any] | None:
        rows = self._all("SELECT cik, company FROM companies WHERE cik = :cik", cik=cik)
        return rows[0] if rows else None

    def metrics(self) -> list[dict[str, Any]]:
        return self._all("SELECT metric_code, data_type, description FROM financial_metrics ORDER BY metric_code")

    def facts(
        self, cik: str, metric: str | None = None, start: date | None = None, end: date | None = None
    ) -> list[dict[str, Any]]:
        return self._all(
            """SELECT f.id AS fact_id, p.cik, p.fiscal_year, p.fiscal_quarter, p.period_end,
                      f.metric_code, f.data_type, f.value, f.unit, f.calculation_method,
                      f.source_tag, f.taxonomy_version, f.source_adsh
               FROM financial_facts f
               JOIN financial_periods p ON p.id = f.financial_period_id
               WHERE p.cik = :cik
                 AND (CAST(:metric AS VARCHAR) IS NULL OR f.metric_code = :metric)
                 AND (CAST(:start AS DATE) IS NULL OR p.period_end >= :start)
                 AND (CAST(:end AS DATE) IS NULL OR p.period_end <= :end)
               ORDER BY p.period_end, f.metric_code""",
            cik=cik,
            metric=metric,
            start=start,
            end=end,
        )

    def fact(self, fact_id: int) -> dict[str, Any] | None:
        rows = self._all(
            """SELECT f.id AS fact_id, c.cik, c.company, p.fiscal_year, p.fiscal_quarter, p.period_end,
                      f.metric_code, f.data_type, f.value, f.unit, f.calculation_method,
                      f.source_tag, f.taxonomy_version, f.source_adsh, f.source_ddate, f.source_qtrs,
                      f.source_value, f.prior_source_adsh, f.prior_source_ddate, f.prior_source_qtrs,
                      f.prior_source_value
               FROM financial_facts f
               JOIN financial_periods p ON p.id = f.financial_period_id
               JOIN companies c ON c.cik = p.cik
               WHERE f.id = :fact_id""",
            fact_id=fact_id,
        )
        return rows[0] if rows else None

    def fact_sources(self, fact_id: int) -> list[dict[str, Any]]:
        return self._all(
            """SELECT source_role, source_adsh, source_tag, taxonomy_version, ddate, qtrs, unit, value
               FROM financial_fact_sources
               WHERE financial_fact_id = :fact_id
               ORDER BY CASE source_role WHEN 'prior_ytd' THEN 2 ELSE 1 END""",
            fact_id=fact_id,
        )

    def ratios(self, cik: str) -> list[dict[str, Any]]:
        return self._all("SELECT * FROM financial_ratios WHERE cik = :cik ORDER BY period_end", cik=cik)

    def period_kpis(self, cik: str) -> list[dict[str, Any]]:
        return self._all(
            """SELECT * FROM company_period_kpi_comparison WHERE cik = :cik ORDER BY period_end""",
            cik=cik,
        )
