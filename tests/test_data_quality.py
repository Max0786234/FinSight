from datetime import date
from decimal import Decimal

import pandas as pd

from finsight.quality.data_quality import (
    SOURCE_RECONCILIATION_COLUMNS,
    DataQualityReport,
    _frame_mismatch_count,
    _raw_source_key,
    _reconcile_raw_num,
    _token,
    _validate_periods,
    expected_source_periods,
)
from tests.sec_fixtures import SYNTHETIC_COMPANIES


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


def _periods(*rows):
    return pd.DataFrame(
        [
            {"company": "ALPHA", "cik": "1", "fiscal_year": year, "fiscal_quarter": quarter, "period_end": end}
            for year, quarter, end in rows
        ]
    )


def _finding(report, check):
    return next(finding for finding in report.findings if finding.check == check)


CALENDAR_2023 = [
    (2023, "Q1", date(2023, 3, 31)),
    (2023, "Q2", date(2023, 6, 30)),
    (2023, "Q3", date(2023, 9, 30)),
    (2023, "Q4", date(2023, 12, 31)),
]


def test_period_checks_pass_for_a_regular_calendar():
    report = DataQualityReport()
    _validate_periods(report, _periods(*CALENDAR_2023), {"1": "ALPHA"}, {"1": set(CALENDAR_2023)})
    assert report.overall_status() == "PASS"


def test_missing_quarter_is_a_spacing_warning_not_silently_accepted():
    report = DataQualityReport()
    _validate_periods(report, _periods(CALENDAR_2023[0], CALENDAR_2023[2], CALENDAR_2023[3]), {"1": "ALPHA"})
    assert _finding(report, "fiscal_period_spacing").category == "WARNING"
    assert report.period_chronology_issues["issue"].tolist() == ["irregular_period_spacing"]


def test_wrong_quarter_label_on_a_normal_gap_is_a_failure():
    mislabelled = [CALENDAR_2023[0], (2023, "Q3", date(2023, 6, 30))]
    report = DataQualityReport()
    _validate_periods(report, _periods(*mislabelled), {"1": "ALPHA"})
    assert _finding(report, "fiscal_quarter_label_progression").category == "FAILURE"


def test_two_labels_for_one_period_end_is_a_chronology_failure():
    clash = [CALENDAR_2023[0], (2023, "Q2", date(2023, 3, 31))]
    report = DataQualityReport()
    _validate_periods(report, _periods(*clash), {"1": "ALPHA"})
    assert _finding(report, "fiscal_period_sequence_and_date_order").category == "FAILURE"


def test_period_coverage_compares_with_source_filings():
    universe = {"1": "ALPHA"}
    report = DataQualityReport()
    _validate_periods(report, _periods(*CALENDAR_2023[:3]), universe, {"1": set(CALENDAR_2023)})
    assert _finding(report, "fiscal_period_coverage").category == "WARNING"  # filed but not in the database

    report = DataQualityReport()
    _validate_periods(report, _periods(*CALENDAR_2023), universe, {"1": set(CALENDAR_2023[:3])})
    assert _finding(report, "fiscal_period_coverage").category == "FAILURE"  # never filed

    report = DataQualityReport()
    _validate_periods(report, _periods(*CALENDAR_2023), universe)
    assert _finding(report, "fiscal_period_coverage").category == "WARNING"  # cannot be checked


def test_expected_source_periods_match_normalized_periods(synthetic_sec_root, synthetic_dataset):
    expected = expected_source_periods(synthetic_sec_root, SYNTHETIC_COMPANIES)
    actual: dict[str, set] = {cik: set() for cik in SYNTHETIC_COMPANIES}
    for row in (
        synthetic_dataset.facts[["cik", "fiscal_year", "fiscal_quarter", "period_end"]].drop_duplicates().itertuples()
    ):
        actual[row.cik].add((int(row.fiscal_year), row.fiscal_quarter, pd.Timestamp(row.period_end).date()))
    assert expected == actual


def test_raw_num_reconciliation_reports_values_in_report_columns(synthetic_sec_root, synthetic_dataset):
    facts = synthetic_dataset.facts
    row = facts.loc[facts["calculation_method"].eq("reported_standalone")].iloc[0]
    sources = pd.DataFrame(
        [
            {
                "source_adsh": row["source_adsh"],
                "source_tag": row["source_tag"],
                "taxonomy_version": row["taxonomy_version"],
                "ddate": row["source_ddate"],
                "qtrs": row["source_qtrs"],
                "unit": row["unit"],
                "value": Decimal(str(row["source_value"])) + 1,
                "segments": None,
                "coreg": None,
            }
        ]
    )
    mismatches, details = _reconcile_raw_num(synthetic_sec_root, sources)
    assert list(mismatches.columns) == SOURCE_RECONCILIATION_COLUMNS
    assert len(mismatches) == 1
    assert Decimal(mismatches.loc[0, "persisted_value"]) == Decimal(mismatches.loc[0, "raw_value"]) + 1
    assert details["matched_raw_source_facts"] == 1


def test_expected_ratios_rules():
    from finsight.quality.data_quality import expected_ratios

    usd = lambda value: (Decimal(value), "USD")  # noqa: E731
    full = {
        "REVENUE": usd("1100"),
        "OPERATING_CASH_FLOW": usd("350"),
        "CAPEX": usd("60"),
        "R_AND_D": usd("105"),
        "TOTAL_ASSETS": usd("5200"),
        "TOTAL_LIABILITIES": usd("3100"),
        "CASH": usd("850"),
    }
    result = expected_ratios(full)
    assert result["free_cash_flow"] == Decimal("290")
    assert result["free_cash_flow_margin_pct"] == Decimal("26.3636")
    assert result["cash_to_liabilities_ratio"] == Decimal("0.2742")

    assert expected_ratios({**full, "REVENUE": usd("0")})["r_and_d_intensity_pct"] is None  # zero denominator
    assert expected_ratios({**full, "CAPEX": (Decimal("60"), "EUR")})["free_cash_flow"] is None  # unit mismatch
    missing = dict(full)
    del missing["CASH"]
    assert expected_ratios(missing)["cash_to_liabilities_ratio"] is None


def test_ratio_check_fails_when_the_view_disagrees_with_the_facts():
    from finsight.quality.data_quality import _validate_ratios

    facts = pd.DataFrame(
        [
            {"cik": "1", "period_end": date(2024, 3, 31), "metric_code": code, "value": value, "unit": "USD"}
            for code, value in (("TOTAL_ASSETS", "200"), ("TOTAL_LIABILITIES", "50"), ("CASH", "25"))
        ]
    )
    periods = pd.DataFrame([{"cik": "1", "period_end": date(2024, 3, 31)}])
    good = {
        "cik": "1",
        "period_end": date(2024, 3, 31),
        "liabilities_to_assets_pct": Decimal("25.0000"),
        "cash_to_liabilities_ratio": Decimal("0.5000"),
    }

    report = DataQualityReport()
    _validate_ratios(report, facts, periods, {"financial_ratios": pd.DataFrame([good])})
    assert _finding(report, "financial_ratios_recomputed").category == "PASS"

    report = DataQualityReport()
    tampered = {**good, "liabilities_to_assets_pct": Decimal("26.0000")}
    _validate_ratios(report, facts, periods, {"financial_ratios": pd.DataFrame([tampered])})
    assert _finding(report, "financial_ratios_recomputed").category == "FAILURE"
