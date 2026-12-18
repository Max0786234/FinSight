"""Hermetic P2 normalization tests on the synthetic SEC scenario (see tests/sec_fixtures.py)."""

from datetime import date
from decimal import Decimal

import pandas as pd
from sqlalchemy import create_engine

from finsight.database import load_financial_data, validate_database_values
from finsight.standardization.dataset import build_financial_dataset, read_financial_dataset, write_financial_dataset
from tests.sec_fixtures import ALPHA_CIK, JANUARY_CIK, SYNTHETIC_COMPANIES


def _fact(dataset, cik, period_end, metric):
    facts = dataset.facts
    rows = facts.loc[facts["cik"].eq(cik) & facts["period_end"].eq(period_end) & facts["metric"].eq(metric)]
    assert len(rows) <= 1, rows
    return None if rows.empty else rows.iloc[0]


def test_standalone_flows_are_reported_and_segments_and_comparatives_ignored(synthetic_dataset):
    revenue = _fact(synthetic_dataset, ALPHA_CIK, date(2023, 3, 31), "REVENUE")
    assert revenue["value"] == Decimal("1000")  # not the 600 segment fact or the 900 comparative
    assert revenue["calculation_method"] == "reported_standalone"
    assert revenue["source_qtrs"] == 1


def test_ytd_only_flows_are_derived_with_both_sources_recorded(synthetic_dataset):
    ocf = _fact(synthetic_dataset, ALPHA_CIK, date(2023, 6, 30), "OPERATING_CASH_FLOW")
    assert ocf["calculation_method"] == "ytd_difference"
    assert ocf["value"] == Decimal("350")  # 650 YTD - 300 Q1
    assert ocf["source_value"] == Decimal("650")
    assert ocf["prior_source_value"] == Decimal("300")
    assert ocf["source_adsh"] == "0001111111-23-000002|0001111111-23-000001"
    capex_q3 = _fact(synthetic_dataset, ALPHA_CIK, date(2023, 9, 30), "CAPEX")
    assert capex_q3["value"] == Decimal("65")  # 175 nine-month YTD - 110 six-month YTD


def test_latest_filed_amendment_replaces_original_period(synthetic_dataset):
    revenue_q3 = _fact(synthetic_dataset, ALPHA_CIK, date(2023, 9, 30), "REVENUE")
    assert revenue_q3["value"] == Decimal("1250")
    assert revenue_q3["source_adsh"] == "0001111111-23-000004"


def test_annual_flows_never_become_q4_values_but_q4_instants_are_kept(synthetic_dataset):
    facts = synthetic_dataset.facts
    q4 = facts.loc[facts["fiscal_quarter"].eq("Q4")]
    assert not q4.empty
    assert set(q4["data_type"]) == {"INSTANT"}
    assert set(q4["calculation_method"]) == {"reported_instant"}


def test_priority_resolves_competing_revenue_tags(synthetic_dataset):
    revenue = _fact(synthetic_dataset, ALPHA_CIK, date(2024, 3, 31), "REVENUE")
    assert revenue["value"] == Decimal("1300")
    assert revenue["source_tag"] == "RevenueFromContractWithCustomerExcludingAssessedTax"


def test_unaccepted_presentation_label_leaves_metric_missing(synthetic_dataset):
    assert _fact(synthetic_dataset, ALPHA_CIK, date(2023, 3, 31), "CASH") is None
    assert _fact(synthetic_dataset, ALPHA_CIK, date(2023, 6, 30), "CASH") is not None


def test_conflicting_same_priority_facts_are_left_unavailable_with_a_warning(synthetic_dataset):
    assert _fact(synthetic_dataset, JANUARY_CIK, date(2023, 7, 31), "OPERATING_INCOME") is None
    warnings = synthetic_dataset.warnings
    assert (warnings["cik"].eq(JANUARY_CIK) & warnings["metric"].eq("OPERATING_INCOME")).sum() == 1


def test_non_monotonic_sec_fiscal_labels_are_preserved_as_reported(synthetic_dataset):
    facts = synthetic_dataset.facts
    january = facts.loc[facts["cik"].eq(JANUARY_CIK) & facts["metric"].eq("TOTAL_ASSETS")].sort_values("period_end")
    labels = list(zip(january["fiscal_year"], january["fiscal_quarter"], strict=True))
    assert labels == [(2022, "Q4"), (2024, "Q1"), (2024, "Q2"), (2024, "Q3"), (2023, "Q4"), (2025, "Q1")]


def test_output_keys_are_unique_and_every_fact_has_provenance(synthetic_dataset):
    facts = synthetic_dataset.facts
    assert not facts.duplicated(["cik", "fiscal_year", "fiscal_quarter", "period_end", "metric"]).any()
    for column in ("source_tag", "taxonomy_version", "source_adsh", "source_ddate", "unit", "calculation_method"):
        assert facts[column].notna().all(), column
    assert set(synthetic_dataset.companies["cik"]) == set(SYNTHETIC_COMPANIES)


def test_empty_source_folder_yields_empty_dataset_not_an_error(tmp_path):
    result = build_financial_dataset(tmp_path, SYNTHETIC_COMPANIES)
    assert result.facts.empty
    assert isinstance(result.warnings, pd.DataFrame)
    assert len(result.companies) == len(SYNTHETIC_COMPANIES)


def test_companies_outside_the_universe_are_ignored(synthetic_sec_root):
    only_alpha = build_financial_dataset(synthetic_sec_root, {ALPHA_CIK: "ALPHA TEST CORP"})
    assert set(only_alpha.facts["cik"]) == {ALPHA_CIK}


def test_written_dataset_reads_back_with_identical_values_and_types(synthetic_dataset, tmp_path):
    write_financial_dataset(synthetic_dataset, tmp_path)
    reread = read_financial_dataset(tmp_path)

    original = synthetic_dataset.facts.reset_index(drop=True)
    assert list(reread.facts.columns) == list(original.columns)
    for column in original.columns:
        left = [None if _missing(value) else value for value in original[column]]
        right = [None if _missing(value) else value for value in reread.facts[column]]
        assert left == right, column
        assert {type(v) for v in left if v is not None} == {type(v) for v in right if v is not None}, column
    pd.testing.assert_frame_equal(reread.companies, synthetic_dataset.companies, check_dtype=False)

    engine = create_engine("sqlite:///:memory:")
    load_financial_data(engine, reread.facts, reread.companies)
    assert validate_database_values(engine, original) == []
    assert load_financial_data(engine, original, synthetic_dataset.companies).facts_unchanged == len(original)
    engine.dispose()


def _missing(value):
    return value is None or (not isinstance(value, (str, Decimal, date)) and pd.isna(value))
