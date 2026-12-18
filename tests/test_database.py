from datetime import date
from pathlib import Path

import pandas as pd
import pytest
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.exc import IntegrityError

from finsight.database import (
    UnsafeDeleteError,
    companies,
    create_schema,
    financial_fact_sources,
    financial_facts,
    financial_periods,
    load_financial_data,
    validate_database_values,
)

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.sec_data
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
        comparison = (
            connection.execute(
                text(validation_sql),
                {
                    "cik": str(sample["cik"]),
                    "fiscal_year": int(sample["fiscal_year"]),
                    "fiscal_quarter": str(sample["fiscal_quarter"]),
                    "period_end": sample["period_end"].isoformat(),
                    "metric_code": str(sample["metric"]),
                },
            )
            .mappings()
            .one()
        )
        assert comparison["database_matches_normalized_dataset"]
        assert comparison["database_matches_source_calculation"]

    with engine.connect() as connection:
        assert connection.execute(select(func.count()).select_from(companies)).scalar_one() == 12
        assert connection.execute(select(func.count()).select_from(financial_facts)).scalar_one() == len(
            financial_dataset.facts
        )
        assert connection.execute(select(func.count()).select_from(financial_fact_sources)).scalar_one() == (
            len(financial_dataset.facts) + int(financial_dataset.facts["calculation_method"].eq("ytd_difference").sum())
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


def test_synthetic_load_is_idempotent_and_reconciles_through_validation_sql(synthetic_dataset):
    facts, company_rows = synthetic_dataset.facts, synthetic_dataset.companies
    engine = create_engine("sqlite:///:memory:")
    first = load_financial_data(engine, facts, company_rows)
    second = load_financial_data(engine, facts, company_rows)

    assert first.companies_inserted == len(company_rows)
    assert first.facts_inserted == len(facts)
    assert (second.facts_inserted, second.facts_updated, second.facts_unchanged) == (0, 0, len(facts))
    assert validate_database_values(engine, facts) == []

    derived = facts.loc[facts["calculation_method"].eq("ytd_difference")].iloc[0]
    validation_sql = (ROOT / "sql" / "validation_queries.sql").read_text(encoding="utf-8").split(";")[0]
    with engine.connect() as connection:
        comparison = (
            connection.execute(
                text(validation_sql),
                {
                    "cik": str(derived["cik"]),
                    "fiscal_year": int(derived["fiscal_year"]),
                    "fiscal_quarter": str(derived["fiscal_quarter"]),
                    "period_end": derived["period_end"].isoformat(),
                    "metric_code": str(derived["metric"]),
                },
            )
            .mappings()
            .one()
        )
        source_rows = connection.execute(select(func.count()).select_from(financial_fact_sources)).scalar_one()
    assert comparison["database_matches_normalized_dataset"]
    assert comparison["database_matches_source_calculation"]
    assert comparison["raw_prior_ytd_value"] is not None
    assert source_rows == len(facts) + int(facts["calculation_method"].eq("ytd_difference").sum())
    engine.dispose()


def test_failed_load_rolls_back_the_whole_transaction(synthetic_dataset):
    engine = create_engine("sqlite:///:memory:")
    broken = synthetic_dataset.facts.copy()
    broken.loc[broken.index[-1], "calculation_method"] = "not_a_method"  # violates a CHECK constraint
    with pytest.raises(IntegrityError):
        load_financial_data(engine, broken, synthetic_dataset.companies)
    with engine.connect() as connection:
        assert connection.execute(select(func.count()).select_from(companies)).scalar_one() == 0
        assert connection.execute(select(func.count()).select_from(financial_facts)).scalar_one() == 0
    engine.dispose()


def test_duplicate_natural_keys_are_rejected_before_any_write(synthetic_dataset):
    engine = create_engine("sqlite:///:memory:")
    duplicated = pd.concat([synthetic_dataset.facts, synthetic_dataset.facts.iloc[[0]]], ignore_index=True)
    with pytest.raises(ValueError, match="duplicate company-period-metric keys"):
        load_financial_data(engine, duplicated, synthetic_dataset.companies)
    engine.dispose()


def _source_count(engine):
    with engine.connect() as connection:
        return connection.execute(select(func.count()).select_from(financial_fact_sources)).scalar_one()


def test_reload_converges_by_removing_facts_absent_from_the_new_dataset(synthetic_dataset):
    engine = create_engine("sqlite:///:memory:")
    facts, company_rows = synthetic_dataset.facts, synthetic_dataset.companies
    load_financial_data(engine, facts, company_rows)

    derived_index = facts.index[facts["calculation_method"].eq("ytd_difference")][0]
    reduced = facts.drop(index=derived_index)
    report = load_financial_data(engine, reduced, company_rows)

    assert report.facts_deleted == 1
    assert report.sources_deleted == 2  # current_ytd + prior_ytd rows of the removed fact
    assert validate_database_values(engine, reduced) == []
    assert _source_count(engine) == len(reduced) + int(reduced["calculation_method"].eq("ytd_difference").sum())
    engine.dispose()


def test_method_change_removes_the_orphaned_prior_ytd_source_row(synthetic_dataset):
    engine = create_engine("sqlite:///:memory:")
    facts, company_rows = synthetic_dataset.facts, synthetic_dataset.companies
    load_financial_data(engine, facts, company_rows)

    revised = facts.copy()
    index = revised.index[revised["calculation_method"].eq("ytd_difference")][0]
    revised.loc[index, ["calculation_method", "source_qtrs", "source_value"]] = [
        "reported_standalone",
        1,
        revised.loc[index, "value"],
    ]
    revised.loc[index, ["prior_source_adsh", "prior_source_ddate", "prior_source_qtrs", "prior_source_value"]] = None
    revised.loc[index, "source_adsh"] = str(revised.loc[index, "source_adsh"]).split("|")[0]
    report = load_financial_data(engine, revised, company_rows)

    assert report.facts_updated == 1
    assert report.facts_deleted == 0
    assert report.sources_deleted == 2  # the old current_ytd and prior_ytd rows
    assert _source_count(engine) == len(revised) + int(revised["calculation_method"].eq("ytd_difference").sum())
    engine.dispose()


def test_partial_dataset_cannot_mass_delete_and_the_load_rolls_back(synthetic_dataset):
    engine = create_engine("sqlite:///:memory:")
    facts, company_rows = synthetic_dataset.facts, synthetic_dataset.companies
    load_financial_data(engine, facts, company_rows)

    half = facts.iloc[: len(facts) // 2]
    with pytest.raises(UnsafeDeleteError, match="would delete"):
        load_financial_data(engine, half, company_rows)
    assert validate_database_values(engine, facts) == []  # nothing was changed

    report = load_financial_data(engine, half, company_rows, max_delete_fraction=1.0)
    assert report.facts_deleted == len(facts) - len(half)
    assert report.periods_deleted > 0
    assert validate_database_values(engine, half) == []
    engine.dispose()


def test_prune_can_be_disabled_and_validation_then_reports_extra_rows(synthetic_dataset):
    engine = create_engine("sqlite:///:memory:")
    facts, company_rows = synthetic_dataset.facts, synthetic_dataset.companies
    load_financial_data(engine, facts, company_rows)

    reduced = facts.iloc[1:]
    report = load_financial_data(engine, reduced, company_rows, prune=False)
    assert report.facts_deleted == 0
    mismatches = validate_database_values(engine, reduced)
    assert len(mismatches) == 1
    assert mismatches[0]["dataset_value"] is None  # present in the database, absent from the dataset
    engine.dispose()
