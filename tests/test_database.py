from datetime import date
from pathlib import Path

from sqlalchemy import create_engine, func, select, text
from sqlalchemy.exc import IntegrityError

from finsight.database import (
    companies,
    create_schema,
    financial_facts,
    financial_fact_sources,
    financial_periods,
    load_financial_data,
    validate_database_values,
)

ROOT = Path(__file__).resolve().parents[1]


def test_database_insertion_is_idempotent_and_matches_actual_dataset(financial_dataset):
    engine = create_engine("sqlite:///:memory:")
    first = load_financial_data(engine, financial_dataset.facts, financial_dataset.companies)
    second = load_financial_data(engine, financial_dataset.facts, financial_dataset.companies)

    assert first.companies_inserted == 12
    assert first.facts_inserted == len(financial_dataset.facts)
    assert second.facts_inserted == 0
    assert second.facts_unchanged == len(financial_dataset.facts)
    assert validate_database_values(engine, financial_dataset.facts) == []

    sample = financial_dataset.facts.iloc[0]
    validation_sql = (ROOT / "sql" / "validation_queries.sql").read_text(encoding="utf-8").split(";")[0]
    with engine.connect() as connection:
        comparison = connection.execute(
            text(validation_sql),
            {
                "cik": str(sample["cik"]),
                "fiscal_year": int(sample["fiscal_year"]),
                "fiscal_quarter": str(sample["fiscal_quarter"]),
                "period_end": sample["period_end"].isoformat(),
                "metric_code": str(sample["metric"]),
            },
        ).mappings().one()
        assert comparison["database_matches_normalized_dataset"]
        assert comparison["database_matches_source_calculation"]

    with engine.connect() as connection:
        assert connection.execute(select(func.count()).select_from(companies)).scalar_one() == 12
        assert connection.execute(select(func.count()).select_from(financial_facts)).scalar_one() == len(financial_dataset.facts)
        assert connection.execute(select(func.count()).select_from(financial_fact_sources)).scalar_one() == (
            len(financial_dataset.facts)
            + int(financial_dataset.facts["calculation_method"].eq("ytd_difference").sum())
        )
    engine.dispose()


def test_database_foreign_key_integrity_rejects_orphan_period():
    engine = create_engine("sqlite:///:memory:")
    create_schema(engine)

    try:
        with engine.begin() as connection:
            connection.execute(
                financial_periods.insert().values(
                    cik="9999999999",
                    fiscal_year=2025,
                    fiscal_quarter="Q1",
                    period_end=date(2025, 3, 31),
                )
            )
    except IntegrityError:
        pass
    else:
        raise AssertionError("Foreign key accepted a period without a company")
    engine.dispose()


def test_database_primary_key_integrity_rejects_duplicate_company():
    engine = create_engine("sqlite:///:memory:")
    create_schema(engine)

    try:
        with engine.begin() as connection:
            connection.execute(companies.insert().values(cik="320193", company="APPLE INC"))
            connection.execute(companies.insert().values(cik="320193", company="DUPLICATE"))
    except IntegrityError:
        pass
    else:
        raise AssertionError("Primary key accepted a duplicate company CIK")
    engine.dispose()