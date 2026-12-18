from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

import pandas as pd
from sqlalchemy import (
    CheckConstraint,
    Column,
    Date,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    Numeric,
    String,
    Table,
    Text,
    UniqueConstraint,
    create_engine,
    delete,
    event,
    select,
    update,
)
from sqlalchemy.engine import Engine

from finsight.settings import Settings, get_settings
from finsight.standardization.concepts import METRIC_CATALOG

METADATA = MetaData()

companies = Table(
    "companies",
    METADATA,
    Column("cik", String(10), primary_key=True),
    Column("company", String(255), nullable=False),
)

financial_periods = Table(
    "financial_periods",
    METADATA,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("cik", String(10), ForeignKey("companies.cik", ondelete="RESTRICT"), nullable=False),
    Column("fiscal_year", Integer, nullable=False),
    Column("fiscal_quarter", String(2), nullable=False),
    Column("period_end", Date, nullable=False),
    CheckConstraint("fiscal_quarter IN ('Q1', 'Q2', 'Q3', 'Q4')", name="ck_financial_period_quarter"),
    UniqueConstraint("cik", "fiscal_year", "fiscal_quarter", "period_end", name="uq_financial_period"),
)
Index("ix_financial_periods_cik_year", financial_periods.c.cik, financial_periods.c.fiscal_year)

financial_metrics = Table(
    "financial_metrics",
    METADATA,
    Column("metric_code", String(40), primary_key=True),
    Column("data_type", String(16), nullable=False),
    Column("description", String(255), nullable=False),
    CheckConstraint("data_type IN ('FLOW', 'INSTANT')", name="ck_financial_metric_data_type"),
)

financial_facts = Table(
    "financial_facts",
    METADATA,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("financial_period_id", Integer, ForeignKey("financial_periods.id", ondelete="RESTRICT"), nullable=False),
    Column("metric_code", String(40), ForeignKey("financial_metrics.metric_code", ondelete="RESTRICT"), nullable=False),
    Column("value", Numeric(30, 6), nullable=False),
    Column("unit", String(32), nullable=False),
    Column("source_tag", String(255), nullable=False),
    Column("taxonomy_version", String(255), nullable=False),
    Column("source_adsh", Text, nullable=False),
    Column("source_ddate", Date, nullable=False),
    Column("source_qtrs", Integer, nullable=False),
    Column("calculation_method", String(32), nullable=False),
    Column("data_type", String(16), nullable=False),
    Column("source_value", Numeric(30, 6), nullable=False),
    Column("prior_source_adsh", String(32)),
    Column("prior_source_ddate", Date),
    Column("prior_source_qtrs", Integer),
    Column("prior_source_value", Numeric(30, 6)),
    CheckConstraint(
        "calculation_method IN ('reported_standalone', 'ytd_difference', 'reported_instant')",
        name="ck_financial_fact_calculation",
    ),
    CheckConstraint("data_type IN ('FLOW', 'INSTANT')", name="ck_financial_fact_data_type"),
    CheckConstraint(
        "(calculation_method = 'ytd_difference' AND prior_source_value IS NOT NULL) OR "
        "(calculation_method <> 'ytd_difference' AND prior_source_value IS NULL)",
        name="ck_financial_fact_prior_source_value",
    ),
    CheckConstraint("source_qtrs BETWEEN 0 AND 4", name="ck_financial_fact_source_qtrs"),
    CheckConstraint(
        "(prior_source_value IS NULL AND prior_source_adsh IS NULL AND prior_source_ddate IS NULL AND prior_source_qtrs IS NULL) OR "
        "(prior_source_value IS NOT NULL AND prior_source_adsh IS NOT NULL AND prior_source_ddate IS NOT NULL AND prior_source_qtrs BETWEEN 0 AND 4)",
        name="ck_financial_fact_prior_source",
    ),
    UniqueConstraint("financial_period_id", "metric_code", name="uq_financial_fact_period_metric"),
)
Index("ix_financial_facts_metric_period", financial_facts.c.metric_code, financial_facts.c.financial_period_id)
Index("ix_financial_facts_source_adsh", financial_facts.c.source_adsh)

financial_fact_sources = Table(
    "financial_fact_sources",
    METADATA,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("financial_fact_id", Integer, ForeignKey("financial_facts.id", ondelete="CASCADE"), nullable=False),
    Column("source_role", String(16), nullable=False),
    Column("source_adsh", String(32), nullable=False),
    Column("source_tag", String(255), nullable=False),
    Column("taxonomy_version", String(255), nullable=False),
    Column("ddate", Date, nullable=False),
    Column("qtrs", Integer, nullable=False),
    Column("unit", String(32), nullable=False),
    Column("value", Numeric(30, 6), nullable=False),
    Column("segments", Text),
    Column("coreg", String(32)),
    CheckConstraint(
        "source_role IN ('standalone', 'current_ytd', 'prior_ytd', 'instant')", name="ck_financial_fact_source_role"
    ),
    CheckConstraint("qtrs BETWEEN 0 AND 4", name="ck_financial_fact_source_qtrs"),
    CheckConstraint("segments IS NULL AND coreg IS NULL", name="ck_financial_fact_source_consolidated"),
    UniqueConstraint("financial_fact_id", "source_role", name="uq_financial_fact_source_role"),
)
Index("ix_financial_fact_sources_adsh_tag", financial_fact_sources.c.source_adsh, financial_fact_sources.c.source_tag)


@dataclass(frozen=True)
class LoadReport:
    companies_inserted: int
    periods_inserted: int
    facts_inserted: int
    facts_updated: int
    facts_unchanged: int
    facts_deleted: int = 0
    sources_deleted: int = 0
    periods_deleted: int = 0
    companies_deleted: int = 0


class UnsafeDeleteError(ValueError):
    """The load would delete an unexpectedly large share of existing facts."""


DELETE_CHUNK = 1000


def split_sql_statements(script: str) -> list[str]:
    """Split a SQL script into statements on top-level semicolons.

    Ignores semicolons inside single-quoted literals and ``--`` comments, which the previous
    ``script.split(";")`` approach would have broken on.
    """
    statements: list[str] = []
    current: list[str] = []
    in_literal = in_comment = False
    index = 0
    while index < len(script):
        char = script[index]
        if in_comment:
            if char == "\n":
                in_comment = False
            current.append(char)
        elif in_literal:
            current.append(char)
            if char == "'":
                if index + 1 < len(script) and script[index + 1] == "'":
                    current.append("'")
                    index += 1
                else:
                    in_literal = False
        elif char == "-" and script.startswith("--", index):
            in_comment = True
            current.append(char)
        elif char == "'":
            in_literal = True
            current.append(char)
        elif char == ";":
            statements.append("".join(current))
            current = []
        else:
            current.append(char)
        index += 1
    statements.append("".join(current))
    cleaned = []
    for statement in statements:
        meaningful = "\n".join(
            line for line in statement.splitlines() if line.strip() and not line.strip().startswith("--")
        )
        if meaningful.strip():
            cleaned.append(statement.strip())
    return cleaned


def create_schema(engine: Engine) -> None:
    if engine.dialect.name == "sqlite":
        event.listen(engine, "connect", _enable_sqlite_foreign_keys)
        with engine.connect() as connection:
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")

    METADATA.create_all(engine)
    views_path = Path(__file__).resolve().parents[1] / "sql" / "views.sql"
    statements = split_sql_statements(views_path.read_text(encoding="utf-8"))
    with engine.begin() as connection:
        for statement in statements:
            if engine.dialect.name == "sqlite":
                statement = statement.replace("CREATE OR REPLACE VIEW", "CREATE VIEW", 1)
                view_name = statement.split()[2]
                connection.exec_driver_sql(f"DROP VIEW IF EXISTS {view_name}")
            connection.exec_driver_sql(statement)


def create_configured_engine(settings: Settings | None = None) -> Engine:
    """Create the PostgreSQL engine from settings; credentials are never logged or formatted into strings."""
    url = (settings or get_settings()).require_database_url()
    return create_engine(url, pool_pre_ping=True)


def load_financial_data(
    engine: Engine,
    facts: pd.DataFrame,
    company_rows: pd.DataFrame,
    *,
    prune: bool = True,
    max_delete_fraction: float = 0.10,
) -> LoadReport:
    """Make the database match ``facts`` exactly, in one transaction.

    New rows are inserted, changed rows updated and identical rows left alone (idempotent). With
    ``prune`` (the default) rows the dataset no longer contains are deleted, so a re-run after a
    mapping change or a revised filing converges instead of leaving stale facts behind. As a guard
    against loading a partial dataset (for example a half-copied SEC folder), the load aborts and
    rolls back if it would delete more than ``max_delete_fraction`` of the existing facts.
    """
    required = {
        "company",
        "cik",
        "fiscal_year",
        "fiscal_quarter",
        "period_end",
        "metric",
        "value",
        "unit",
        "source_tag",
        "taxonomy_version",
        "source_adsh",
        "source_ddate",
        "source_qtrs",
        "calculation_method",
        "data_type",
        "source_value",
        "prior_source_adsh",
        "prior_source_ddate",
        "prior_source_qtrs",
        "prior_source_value",
    }
    missing = required.difference(facts.columns)
    if missing:
        raise ValueError(f"Financial dataset is missing columns: {', '.join(sorted(missing))}")
    if facts.duplicated(["cik", "fiscal_year", "fiscal_quarter", "period_end", "metric"]).any():
        raise ValueError("Financial dataset contains duplicate company-period-metric keys")

    create_schema(engine)
    companies_inserted = periods_inserted = facts_inserted = facts_updated = facts_unchanged = 0
    facts_deleted = sources_deleted = periods_deleted = companies_deleted = 0
    with engine.begin() as connection:
        existing_companies = {
            row["cik"]: row["company"]
            for row in connection.execute(select(companies.c.cik, companies.c.company)).mappings()
        }
        company_records = [
            {"cik": str(row.cik), "company": str(row.company)} for row in company_rows.itertuples(index=False)
        ]
        new_companies = [row for row in company_records if row["cik"] not in existing_companies]
        if new_companies:
            connection.execute(companies.insert(), new_companies)
            companies_inserted = len(new_companies)
        for record in company_records:
            if record["cik"] in existing_companies and existing_companies[record["cik"]] != record["company"]:
                connection.execute(
                    update(companies).where(companies.c.cik == record["cik"]).values(company=record["company"])
                )

        metric_records = [
            {"metric_code": code, "data_type": data_type, "description": description}
            for code, (data_type, description) in METRIC_CATALOG.items()
        ]
        existing_metrics = set(connection.execute(select(financial_metrics.c.metric_code)).scalars())
        new_metrics = [row for row in metric_records if row["metric_code"] not in existing_metrics]
        if new_metrics:
            connection.execute(financial_metrics.insert(), new_metrics)

        period_key_columns = ["cik", "fiscal_year", "fiscal_quarter", "period_end"]
        period_records = facts[period_key_columns].drop_duplicates().to_dict(orient="records")
        existing_periods = {
            (row["cik"], row["fiscal_year"], row["fiscal_quarter"], row["period_end"]): row["id"]
            for row in connection.execute(select(financial_periods)).mappings()
        }
        new_periods = [
            {
                key: _date_aware(record[key]) if key == "period_end" else _python_value(record[key])
                for key in period_key_columns
            }
            for record in period_records
            if _period_key(record) not in existing_periods
        ]
        if new_periods:
            connection.execute(financial_periods.insert(), new_periods)
            periods_inserted = len(new_periods)
        period_ids = {
            (row["cik"], row["fiscal_year"], row["fiscal_quarter"], row["period_end"]): row["id"]
            for row in connection.execute(select(financial_periods)).mappings()
        }

        existing_fact_rows = {
            (row["financial_period_id"], row["metric_code"]): row
            for row in connection.execute(select(financial_facts)).mappings()
        }
        insert_records = []
        desired_fact_keys: set[tuple[int, str]] = set()
        for row in facts.to_dict(orient="records"):
            period_key = (
                str(row["cik"]),
                int(row["fiscal_year"]),
                str(row["fiscal_quarter"]),
                _date_aware(row["period_end"]),
            )
            period_id = period_ids[period_key]
            record = {
                "financial_period_id": period_id,
                "metric_code": str(row["metric"]),
                "value": _decimal(row["value"]),
                "unit": str(row["unit"]),
                "source_tag": str(row["source_tag"]),
                "taxonomy_version": str(row["taxonomy_version"]),
                "source_adsh": str(row["source_adsh"]),
                "source_ddate": _date_aware(row["source_ddate"]),
                "source_qtrs": int(row["source_qtrs"]),
                "calculation_method": str(row["calculation_method"]),
                "data_type": str(row["data_type"]),
                "source_value": _decimal(row["source_value"]),
                "prior_source_adsh": None if _is_null(row["prior_source_adsh"]) else str(row["prior_source_adsh"]),
                "prior_source_ddate": None
                if _is_null(row["prior_source_ddate"])
                else _date_aware(row["prior_source_ddate"]),
                "prior_source_qtrs": None if _is_null(row["prior_source_qtrs"]) else int(row["prior_source_qtrs"]),
                "prior_source_value": _decimal(row["prior_source_value"])
                if not _is_null(row["prior_source_value"])
                else None,
            }
            desired_fact_keys.add((period_id, record["metric_code"]))
            existing = existing_fact_rows.get((period_id, record["metric_code"]))
            if existing is None:
                insert_records.append(record)
                continue
            comparable = {key: existing[key] for key in record}
            comparable["value"] = _decimal(comparable["value"])
            comparable["source_value"] = _decimal(comparable["source_value"])
            if comparable["prior_source_value"] is not None:
                comparable["prior_source_value"] = _decimal(comparable["prior_source_value"])
            if comparable == record:
                facts_unchanged += 1
            else:
                connection.execute(
                    update(financial_facts).where(financial_facts.c.id == existing["id"]).values(**record)
                )
                facts_updated += 1
        if insert_records:
            connection.execute(financial_facts.insert(), insert_records)
            facts_inserted = len(insert_records)

        fact_ids = {
            (row["financial_period_id"], row["metric_code"]): row["id"]
            for row in connection.execute(
                select(financial_facts.c.id, financial_facts.c.financial_period_id, financial_facts.c.metric_code)
            ).mappings()
        }
        source_records = []
        for row in facts.to_dict(orient="records"):
            period_key = (
                str(row["cik"]),
                int(row["fiscal_year"]),
                str(row["fiscal_quarter"]),
                _date_aware(row["period_end"]),
            )
            fact_id = fact_ids[(period_ids[period_key], str(row["metric"]))]
            derived = str(row["calculation_method"]) == "ytd_difference"
            source_records.append(
                {
                    "financial_fact_id": fact_id,
                    "source_role": "current_ytd"
                    if derived
                    else ("instant" if row["data_type"] == "INSTANT" else "standalone"),
                    "source_adsh": str(row["source_adsh"]).split("|")[0],
                    "source_tag": str(row["source_tag"]),
                    "taxonomy_version": str(row["taxonomy_version"]),
                    "ddate": _date_aware(row["source_ddate"]),
                    "qtrs": int(row["source_qtrs"]),
                    "unit": str(row["unit"]),
                    "value": _decimal(row["source_value"]),
                    "segments": None,
                    "coreg": None,
                }
            )
            if derived:
                source_records.append(
                    {
                        "financial_fact_id": fact_id,
                        "source_role": "prior_ytd",
                        "source_adsh": str(row["prior_source_adsh"]),
                        "source_tag": str(row["source_tag"]),
                        "taxonomy_version": str(row["taxonomy_version"]),
                        "ddate": _date_aware(row["prior_source_ddate"]),
                        "qtrs": int(row["prior_source_qtrs"]),
                        "unit": str(row["unit"]),
                        "value": _decimal(row["prior_source_value"]),
                        "segments": None,
                        "coreg": None,
                    }
                )

        existing_sources = {
            (row["financial_fact_id"], row["source_role"]): row
            for row in connection.execute(select(financial_fact_sources)).mappings()
        }
        source_inserts = []
        for record in source_records:
            existing = existing_sources.get((record["financial_fact_id"], record["source_role"]))
            if existing is None:
                source_inserts.append(record)
            elif any(existing[key] != value for key, value in record.items()):
                connection.execute(
                    update(financial_fact_sources).where(financial_fact_sources.c.id == existing["id"]).values(**record)
                )
        if source_inserts:
            connection.execute(financial_fact_sources.insert(), source_inserts)

        if prune:
            stale_fact_ids = [fact_id for key, fact_id in fact_ids.items() if key not in desired_fact_keys]
            existing_fact_count = len(existing_fact_rows)
            if existing_fact_count and len(stale_fact_ids) > max_delete_fraction * existing_fact_count:
                raise UnsafeDeleteError(
                    f"Load would delete {len(stale_fact_ids)} of {existing_fact_count} existing facts "
                    f"(limit {max_delete_fraction:.0%}); check the source folders or pass a higher max_delete_fraction"
                )
            desired_source_keys = {(record["financial_fact_id"], record["source_role"]) for record in source_records}
            stale_fact_set = set(stale_fact_ids)
            stale_source_ids = [
                row["id"]
                for key, row in existing_sources.items()
                if key not in desired_source_keys or key[0] in stale_fact_set
            ]
            sources_deleted = _delete_ids(connection, financial_fact_sources, stale_source_ids)
            facts_deleted = _delete_ids(connection, financial_facts, stale_fact_ids)

            desired_period_ids = {period_ids[_period_key(record)] for record in period_records}
            referenced_period_ids = set(connection.execute(select(financial_facts.c.financial_period_id)).scalars())
            stale_period_ids = [
                period_id
                for period_id in period_ids.values()
                if period_id not in desired_period_ids and period_id not in referenced_period_ids
            ]
            periods_deleted = _delete_ids(connection, financial_periods, stale_period_ids)

            desired_ciks = {record["cik"] for record in company_records}
            ciks_with_periods = set(connection.execute(select(financial_periods.c.cik)).scalars())
            stale_ciks = [cik for cik in existing_companies if cik not in desired_ciks and cik not in ciks_with_periods]
            for start in range(0, len(stale_ciks), DELETE_CHUNK):
                chunk = stale_ciks[start : start + DELETE_CHUNK]
                companies_deleted += connection.execute(delete(companies).where(companies.c.cik.in_(chunk))).rowcount

    return LoadReport(
        companies_inserted,
        periods_inserted,
        facts_inserted,
        facts_updated,
        facts_unchanged,
        facts_deleted,
        sources_deleted,
        periods_deleted,
        companies_deleted,
    )


def _delete_ids(connection: Any, table: Table, ids: list[int]) -> int:
    deleted = 0
    for start in range(0, len(ids), DELETE_CHUNK):
        chunk = ids[start : start + DELETE_CHUNK]
        deleted += connection.execute(delete(table).where(table.c.id.in_(chunk))).rowcount
    return deleted


def validate_database_values(engine: Engine, facts: pd.DataFrame) -> list[dict[str, Any]]:
    """Compare persisted values with the dataset in both directions.

    Reports dataset rows that are missing or different in the database, and database rows the
    dataset does not contain (``dataset_value`` is ``None`` for those).
    """
    with engine.connect() as connection:
        rows = connection.execute(
            select(
                financial_periods.c.cik,
                financial_periods.c.fiscal_year,
                financial_periods.c.fiscal_quarter,
                financial_periods.c.period_end,
                financial_facts.c.metric_code,
                financial_facts.c.value,
            ).join(financial_facts, financial_facts.c.financial_period_id == financial_periods.c.id)
        ).mappings()
        database_values = {
            (row["cik"], row["fiscal_year"], row["fiscal_quarter"], row["period_end"], row["metric_code"]): _decimal(
                row["value"]
            )
            for row in rows
        }

    mismatches = []
    dataset_keys = set()
    for row in facts.to_dict(orient="records"):
        key = (
            str(row["cik"]),
            int(row["fiscal_year"]),
            str(row["fiscal_quarter"]),
            _date_aware(row["period_end"]),
            str(row["metric"]),
        )
        dataset_keys.add(key)
        expected = _decimal(row["value"])
        actual = database_values.get(key)
        if actual != expected:
            mismatches.append({"key": key, "dataset_value": expected, "database_value": actual})
    for key, actual in database_values.items():
        if key not in dataset_keys:
            mismatches.append({"key": key, "dataset_value": None, "database_value": actual})
    return mismatches


def _enable_sqlite_foreign_keys(dbapi_connection: Any, _connection_record: Any) -> None:
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


def _period_key(record: dict[str, Any]) -> tuple[Any, ...]:
    return (
        str(record["cik"]),
        int(record["fiscal_year"]),
        str(record["fiscal_quarter"]),
        _date_aware(record["period_end"]),
    )


def _date_aware(value: Any):
    if hasattr(value, "date") and not isinstance(value, str):
        return value.date() if hasattr(value, "hour") else value
    if isinstance(value, str):
        return pd.Timestamp(value).date()
    return value


def _decimal(value: Any) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(str(value))


def _is_null(value: Any) -> bool:
    return value is None or (not isinstance(value, Decimal) and pd.isna(value))


def _python_value(value: Any) -> Any:
    return value.item() if hasattr(value, "item") else value
