from datetime import date
from decimal import Decimal

import pandas as pd

from finsight.quality.data_quality import (
    DataQualityReport,
    _frame_mismatch_count,
    _raw_source_key,
    _token,
    _validate_periods,
)


def test_quality_report_keeps_expected_sparsity_separate_from_failures():
    report = DataQualityReport()
    report.add("PASS", "structure", "valid", "valid")
    report.add("EXPECTED SPARSITY", "missing_q4_flow", "unavailable", "unavailable")
    report.add("WARNING", "unusual_sign", "review", "one row")
    report.add("FAILURE", "period_order", "chronological", "non-monotonic")

    assert report.counts() == {
        "PASS": 1,
        "EXPECTED SPARSITY": 1,
        "WARNING": 1,
        "FAILURE": 1,
    }
    assert report.overall_status() == "FAILURE"


def test_raw_source_key_normalizes_sec_text_and_database_dates():
    raw = {
        "source_adsh": "a",
        "source_tag": "Assets",
        "taxonomy_version": "us-gaap/2025",
        "ddate": "20251231",
        "qtrs": "0",
        "unit": "USD",
        "segments": None,
        "coreg": None,
    }
    stored = {**raw, "ddate": date(2025, 12, 31), "qtrs": 0}

    assert _raw_source_key(raw) == _raw_source_key(stored)
    assert _token("20251231") == _token(date(2025, 12, 31))
    assert _token(20251231.0) == _token(date(2025, 12, 31))


def test_p4_csv_comparison_preserves_decimal_precision():
    expected = pd.DataFrame({"cik": ["1"], "amount": [Decimal("134941333333.33333")]})
    exact_csv_value = pd.DataFrame({"cik": ["1"], "amount": ["134941333333.33333"]})
    rounded_csv_value = pd.DataFrame({"cik": ["1"], "amount": ["134941333333.33331"]})

    assert _frame_mismatch_count(expected, exact_csv_value, ["cik"]) == 0
    assert _frame_mismatch_count(expected, rounded_csv_value, ["cik"]) == 1


def test_period_chronology_uses_period_end_not_fiscal_year_index_for_non_calendar_years():
    periods = pd.DataFrame(
        [
            {
                "company": "NVIDIA CORP",
                "cik": "1045810",
                "fiscal_year": 2022,
                "fiscal_quarter": "Q4",
                "period_end": date(2023, 1, 31),
                "source_adshs": "0001045810-23-000017",
            },
            {
                "company": "NVIDIA CORP",
                "cik": "1045810",
                "fiscal_year": 2024,
                "fiscal_quarter": "Q1",
                "period_end": date(2023, 4, 30),
                "source_adshs": "0001045810-23-000093",
            },
            {
                "company": "NVIDIA CORP",
                "cik": "1045810",
                "fiscal_year": 2024,
                "fiscal_quarter": "Q2",
                "period_end": date(2023, 7, 31),
                "source_adshs": "0001045810-23-000175",
            },
            {
                "company": "NVIDIA CORP",
                "cik": "1045810",
                "fiscal_year": 2024,
                "fiscal_quarter": "Q3",
                "period_end": date(2023, 10, 31),
                "source_adshs": "0001045810-23-000227",
            },
            {
                "company": "NVIDIA CORP",
                "cik": "1045810",
                "fiscal_year": 2023,
                "fiscal_quarter": "Q4",
                "period_end": date(2024, 1, 31),
                "source_adshs": "0001045810-24-000029",
            },
        ]
    )
    report = DataQualityReport()
    _validate_periods(report, periods)

    assert report.period_chronology_issues.empty
    assert report.findings[-1].category == "PASS"


def test_empty_quality_artifacts_are_header_only_csvs(tmp_path):
    report = DataQualityReport()
    report.write(tmp_path)

    source_rows = pd.read_csv(tmp_path / "raw_reconciliation_mismatches.csv")
    period_rows = pd.read_csv(tmp_path / "period_chronology_issues.csv")
    assert source_rows.empty
    assert {"source_key", "issue", "reconciliation_scope"}.issubset(source_rows.columns)
    assert period_rows.empty
    assert {"cik", "previous_period_end", "current_period_end"}.issubset(period_rows.columns)