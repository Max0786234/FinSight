from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import pandas as pd
from sqlalchemy import text
from sqlalchemy.engine import Engine

from finsight.analytics.kpi_analysis import build_kpi_outputs
from finsight.ingestion.sec_loader import get_quarter_directories
from finsight.io import atomic_write_csv, atomic_write_text
from finsight.profiling.company_profile import CANDIDATE_CIKS
from finsight.settings import PROJECT_ROOT
from finsight.standardization.concepts import METRIC_CATALOG

# Spacing between consecutive fiscal periods (days). Matches the P3 views and P6 analysis.
MIN_QUARTER_GAP_DAYS = 70
MAX_QUARTER_GAP_DAYS = 110
NEXT_FISCAL_QUARTER = {"Q1": "Q2", "Q2": "Q3", "Q3": "Q4", "Q4": "Q1"}
SOURCE_FORMS = {"10-Q", "10-Q/A", "10-K", "10-K/A"}
FLOW_METRICS = {code for code, (kind, _) in METRIC_CATALOG.items() if kind == "FLOW"}
INSTANT_METRICS = {code for code, (kind, _) in METRIC_CATALOG.items() if kind == "INSTANT"}
METRIC_CODES = set(METRIC_CATALOG)
PERIOD_KEY = ["cik", "fiscal_year", "fiscal_quarter", "period_end"]
FACT_KEY = PERIOD_KEY + ["metric_code"]
CURRENT_SOURCE_ROLE = {
    "reported_standalone": "standalone",
    "reported_instant": "instant",
    "ytd_difference": "current_ytd",
}

P4_OUTPUT_KEYS = {
    "company_kpi_observations": ["cik", "fiscal_year", "fiscal_quarter", "period_end", "metric_code"],
    "company_period_kpis": PERIOD_KEY,
    "company_kpi_summary": ["cik", "metric_code"],
    "growth_analysis": FACT_KEY,
    "profitability_analysis": PERIOD_KEY,
    "cash_flow_analysis": FACT_KEY,
    "cash_position_analysis": FACT_KEY,
    "annual_trends": ["cik", "fiscal_year", "metric_code", "data_type", "unit"],
    "variance_inputs": FACT_KEY,
    "time_series_inputs": FACT_KEY + ["unit"],
    "financial_ratios": PERIOD_KEY,
}
PERIOD_CHRONOLOGY_COLUMNS = [
    "company",
    "cik",
    "issue",
    "previous_fiscal_period",
    "previous_period_end",
    "previous_source_adshs",
    "current_fiscal_period",
    "current_period_end",
    "current_source_adshs",
    "period_end_day_delta",
]
SOURCE_RECONCILIATION_COLUMNS = [
    "reconciliation_scope",
    "fact_id",
    "metric",
    "issue",
    "source_key",
    "raw_value",
    "persisted_value",
]


@dataclass(frozen=True)
class Finding:
    category: str
    check: str
    expected: str
    observed: str
    details: str = ""


@dataclass
class DataQualityReport:
    findings: list[Finding] = field(default_factory=list)
    company_metric_coverage: pd.DataFrame = field(default_factory=pd.DataFrame)
    quarter_metric_coverage: pd.DataFrame = field(default_factory=pd.DataFrame)
    period_chronology_issues: pd.DataFrame = field(default_factory=pd.DataFrame)
    source_reconciliation_mismatches: pd.DataFrame = field(default_factory=pd.DataFrame)
    p4_output_checks: pd.DataFrame = field(default_factory=pd.DataFrame)

    def add(
        self,
        category: str,
        check: str,
        expected: Any,
        observed: Any,
        details: Any = "",
    ) -> None:
        allowed = {"PASS", "EXPECTED SPARSITY", "WARNING", "FAILURE"}
        if category not in allowed:
            raise ValueError(f"Unsupported data-quality category: {category}")
        self.findings.append(Finding(category, check, str(expected), str(observed), _format_details(details)))

    def counts(self) -> dict[str, int]:
        return {
            category: sum(finding.category == category for finding in self.findings)
            for category in ("PASS", "EXPECTED SPARSITY", "WARNING", "FAILURE")
        }

    def overall_status(self) -> str:
        counts = self.counts()
        if counts["FAILURE"]:
            return "FAILURE"
        if counts["WARNING"]:
            return "WARNING"
        return "PASS"

    def write(self, output_dir: str | Path) -> None:
        target = Path(output_dir)
        target.mkdir(parents=True, exist_ok=True)
        atomic_write_csv(pd.DataFrame([asdict(item) for item in self.findings]), target / "p5_findings.csv")
        atomic_write_csv(self.company_metric_coverage, target / "company_metric_coverage.csv")
        atomic_write_csv(self.quarter_metric_coverage, target / "quarter_metric_coverage.csv")
        atomic_write_csv(
            self.period_chronology_issues.reindex(columns=PERIOD_CHRONOLOGY_COLUMNS),
            target / "period_chronology_issues.csv",
        )
        atomic_write_csv(
            self.source_reconciliation_mismatches.reindex(columns=SOURCE_RECONCILIATION_COLUMNS),
            target / "raw_reconciliation_mismatches.csv",
        )
        atomic_write_csv(self.p4_output_checks, target / "p4_output_checks.csv")
        summary = {
            "generated_at": datetime.now(UTC).isoformat(),
            "overall_status": self.overall_status(),
            "counts": self.counts(),
            "finding_count": len(self.findings),
        }
        atomic_write_text(json.dumps(summary, indent=2), target / "p5_summary.json")


def run_pipeline_audit(
    engine: Engine,
    project_root: str | Path,
    p4_output_dir: str | Path | None = None,
    companies: Mapping[str, str] | None = None,
) -> DataQualityReport:
    """Audit live database, original SEC source rows, P3 views, and P4 exports."""
    root = Path(project_root)
    outputs_root = Path(p4_output_dir or root / "data" / "analytics")
    report = DataQualityReport()
    universe = dict(CANDIDATE_CIKS if companies is None else companies)

    with engine.connect() as connection:
        if engine.dialect.name == "postgresql":
            # One REPEATABLE READ, read-only transaction: every query sees the same snapshot even if a
            # load commits while the audit runs.
            connection = connection.execution_options(isolation_level="REPEATABLE READ", postgresql_readonly=True)
        companies = pd.read_sql_query(text("SELECT cik, company FROM companies"), connection)
        periods = pd.read_sql_query(
            text("""SELECT c.company, p.cik, p.fiscal_year, p.fiscal_quarter, p.period_end,
                    (SELECT string_agg(DISTINCT split_part(f.source_adsh, '|', 1), ';'
                              ORDER BY split_part(f.source_adsh, '|', 1))
                     FROM financial_facts f WHERE f.financial_period_id=p.id) AS source_adshs
                 FROM financial_periods p JOIN companies c ON c.cik=p.cik"""),
            connection,
        )
        facts = pd.read_sql_query(
            text("""SELECT f.id AS fact_id, c.company, p.cik, p.fiscal_year,
                         p.fiscal_quarter, p.period_end, f.metric_code,
                         m.data_type AS catalog_data_type, f.data_type,
                         f.value, f.unit, f.source_tag, f.taxonomy_version,
                         f.source_adsh, f.source_ddate, f.source_qtrs,
                         f.calculation_method, f.source_value,
                         f.prior_source_adsh, f.prior_source_ddate,
                         f.prior_source_qtrs, f.prior_source_value
                  FROM financial_facts f
                  JOIN financial_periods p ON p.id=f.financial_period_id
                  JOIN companies c ON c.cik=p.cik
                  JOIN financial_metrics m ON m.metric_code=f.metric_code"""),
            connection,
        )
        sources = pd.read_sql_query(
            text("""SELECT financial_fact_id, source_role, source_adsh, source_tag,
                         taxonomy_version, ddate, qtrs, unit, value, segments, coreg
                  FROM financial_fact_sources"""),
            connection,
        )
        p3 = load_p3_views_from_connection(connection)

    _validate_companies(report, companies, universe)
    _validate_periods(report, periods, universe, expected_source_periods(root, universe))
    _validate_facts(report, facts, p3)
    _validate_sources(report, facts, sources, root)
    normalized_source_mismatches = report.source_reconciliation_mismatches.copy()
    raw_mismatches, raw_scan_details = _reconcile_raw_num(root, sources)
    if not normalized_source_mismatches.empty:
        normalized_source_mismatches["reconciliation_scope"] = "persisted source relationship"
    if not raw_mismatches.empty:
        raw_mismatches["reconciliation_scope"] = "raw NUM file"
    report.source_reconciliation_mismatches = pd.concat(
        [normalized_source_mismatches, raw_mismatches], ignore_index=True, sort=False
    )
    report.add(
        "PASS" if raw_mismatches.empty else "FAILURE",
        "persisted_source_facts_match_downloaded_num",
        "every distinct stored source fact matches one raw NUM fact",
        f"mismatches={len(raw_mismatches)}",
        raw_scan_details,
    )
    report.add(
        "PASS" if raw_scan_details["duplicate_submission_accessions"] == 0 else "WARNING",
        "source_accession_directory_uniqueness",
        "each source accession appears in one downloaded SUB quarter",
        f"duplicate_accessions={raw_scan_details['duplicate_submission_accessions']}",
    )
    report.add(
        "PASS" if raw_scan_details["duplicate_raw_rows"] == 0 else "WARNING",
        "raw_num_fact_key_uniqueness",
        "no repeated NUM identities for persisted source facts",
        f"duplicate_rows={raw_scan_details['duplicate_raw_rows']}",
    )
    _validate_analytics(report, facts, p3)
    _validate_ratios(report, facts, periods, p3)
    _validate_coverage(report, companies, periods, facts, p3, universe)
    _validate_p4_outputs(report, p3, outputs_root)
    return report


def load_p3_views_from_connection(connection) -> dict[str, pd.DataFrame]:
    """Load P3 views using an existing connection for consistent audit reads."""
    view_names = {
        "company_kpi_observations": "company_period_financial_metrics",
        "company_period_kpis": "company_period_kpi_comparison",
        "growth_analysis": "quarterly_growth_metrics",
        "variance_inputs": "financial_variance_inputs",
        "annual_trends": "annual_financial_trends",
        "time_series_inputs": "financial_time_series_inputs",
        "balance_sheet_inputs": "assets_liabilities_cash",
        "financial_ratios": "financial_ratios",
    }
    return {key: pd.read_sql_query(text(f"SELECT * FROM {view}"), connection) for key, view in view_names.items()}


def _validate_companies(report: DataQualityReport, companies: pd.DataFrame, universe: Mapping[str, str]) -> None:
    expected = set(universe)
    actual = set(companies["cik"].astype(str))
    report.add(
        "PASS" if actual == expected else "FAILURE",
        "company_cik_coverage",
        f"exactly {len(expected)} candidate CIKs",
        f"{len(actual)} CIKs",
        {"missing": sorted(expected - actual), "unexpected": sorted(actual - expected)},
    )
    valid = companies["cik"].astype(str).map(lambda value: bool(re.fullmatch(r"[0-9]{1,10}", value)) and int(value) > 0)
    invalid_count = int((~valid).sum())
    report.add(
        "PASS" if invalid_count == 0 else "FAILURE",
        "company_identifier_format",
        "positive numeric CIK text of at most 10 digits",
        f"invalid={invalid_count}",
        companies.loc[~valid, ["cik", "company"]].to_dict(orient="records"),
    )
    duplicate_count = int(companies["cik"].duplicated().sum())
    report.add(
        "PASS" if duplicate_count == 0 else "FAILURE",
        "company_identifier_uniqueness",
        "one row per CIK",
        f"duplicates={duplicate_count}",
    )


def expected_source_periods(root: str | Path, universe: Mapping[str, str]) -> dict[str, set[tuple[int, str, date]]]:
    """Fiscal periods the SEC source says each company filed (10-Q/10-K and amendments).

    Returns ``{cik: {(fiscal_year, fiscal_quarter, period_end), ...}}`` from every SUB file, with
    FY filings labelled Q4 as P2 does. This replaces the hard-coded "14 periods per company" so new
    quarters and companies are validated without code changes.
    """
    expected: dict[str, set[tuple[int, str, date]]] = {cik: set() for cik in universe}
    for quarter_dir in get_quarter_directories(root):
        sub_path = quarter_dir / "sub.txt"
        if not sub_path.exists():
            continue
        submissions = pd.read_csv(sub_path, sep="\t", dtype="string", usecols=["cik", "form", "fy", "fp", "period"])
        submissions["cik"] = submissions["cik"].str.strip()
        submissions = submissions.loc[
            submissions["cik"].isin(list(universe))
            & submissions["form"].isin(SOURCE_FORMS)
            & submissions["fp"].isin(["Q1", "Q2", "Q3", "FY"])
        ]
        for row in submissions.itertuples(index=False):
            period_end = pd.Timestamp(str(row.period).strip()).date()
            quarter = "Q4" if row.fp == "FY" else str(row.fp)
            expected[str(row.cik)].add((int(_token(row.fy)), quarter, period_end))
    return expected


def _validate_periods(
    report: DataQualityReport,
    periods: pd.DataFrame,
    universe: Mapping[str, str] | None = None,
    expected_periods: Mapping[str, set[tuple[int, str, date]]] | None = None,
) -> None:
    universe = CANDIDATE_CIKS if universe is None else universe
    periods = periods.copy()
    periods["period_end"] = pd.to_datetime(periods["period_end"]).dt.date
    if "source_adshs" not in periods.columns:
        periods["source_adshs"] = None

    if expected_periods is None:
        report.add(
            "WARNING",
            "fiscal_period_coverage",
            "database periods equal the periods filed in the SEC source",
            "not checked: no SEC source periods supplied",
        )
    else:
        actual: dict[str, set[tuple[int, str, date]]] = {cik: set() for cik in universe}
        for row in periods.itertuples(index=False):
            actual.setdefault(str(row.cik), set()).add((int(row.fiscal_year), str(row.fiscal_quarter), row.period_end))
        unexpected = {
            cik: sorted(str(key) for key in keys - set(expected_periods.get(cik, set())))
            for cik, keys in actual.items()
        }
        missing = {
            cik: sorted(str(key) for key in set(keys) - actual.get(cik, set()))
            for cik, keys in expected_periods.items()
        }
        unexpected = {cik: keys for cik, keys in unexpected.items() if keys}
        missing = {cik: keys for cik, keys in missing.items() if keys}
        expected_total = sum(len(keys) for keys in expected_periods.values())
        # A period the source never filed is a correctness failure; a filed period with no
        # catalog facts is a coverage gap worth surfacing but not a wrong number.
        category = "FAILURE" if unexpected else "WARNING" if missing else "PASS"
        report.add(
            category,
            "fiscal_period_coverage",
            f"database periods equal the {expected_total} fiscal periods filed in the SEC source",
            f"{len(periods)} database periods; unexpected={sum(map(len, unexpected.values()))}; "
            f"missing={sum(map(len, missing.values()))}",
            {"unexpected": unexpected, "missing": missing},
        )

    duplicate_keys = ["cik", "fiscal_year", "fiscal_quarter", "period_end"]
    duplicates = int(periods.duplicated(duplicate_keys).sum())
    report.add(
        "PASS" if duplicates == 0 else "FAILURE",
        "duplicate_fiscal_periods",
        "zero duplicate company/fiscal-period/period-end keys",
        f"duplicates={duplicates}",
    )

    valid_quarter = periods["fiscal_quarter"].isin({"Q1", "Q2", "Q3", "Q4"})
    invalid_quarters = int((~valid_quarter).sum())
    report.add(
        "PASS" if invalid_quarters == 0 else "FAILURE",
        "fiscal_quarter_labels",
        "Q1 through Q4 only",
        f"invalid={invalid_quarters}",
    )

    # Chronology is keyed on period_end only: SEC fiscal_year labels are not monotonic for every
    # issuer (NVIDIA). Each consecutive pair of a company's periods is checked against three rules.
    ordered = periods.sort_values(["cik", "period_end"], kind="mergesort")
    issues: list[dict[str, Any]] = []
    for cik, group in ordered.groupby("cik", sort=False):
        rows = list(group.itertuples(index=False))
        for prior, row in zip(rows, rows[1:], strict=False):
            day_delta = (row.period_end - prior.period_end).days
            if day_delta <= 0:
                issue = "non_increasing_period_end"
            elif not MIN_QUARTER_GAP_DAYS <= day_delta <= MAX_QUARTER_GAP_DAYS:
                issue = "irregular_period_spacing"
            elif NEXT_FISCAL_QUARTER.get(str(prior.fiscal_quarter)) != str(row.fiscal_quarter):
                issue = "fiscal_quarter_label_jump"
            else:
                continue
            issues.append(
                {
                    "company": row.company,
                    "cik": cik,
                    "issue": issue,
                    "previous_fiscal_period": f"FY{prior.fiscal_year} {prior.fiscal_quarter}",
                    "previous_period_end": prior.period_end,
                    "previous_source_adshs": prior.source_adshs,
                    "current_fiscal_period": f"FY{row.fiscal_year} {row.fiscal_quarter}",
                    "current_period_end": row.period_end,
                    "current_source_adshs": row.source_adshs,
                    "period_end_day_delta": day_delta,
                }
            )
    report.period_chronology_issues = pd.DataFrame(issues, columns=PERIOD_CHRONOLOGY_COLUMNS)

    def of_kind(kind: str) -> list[dict[str, Any]]:
        return [issue for issue in issues if issue["issue"] == kind]

    report.add(
        "PASS" if not of_kind("non_increasing_period_end") else "FAILURE",
        "fiscal_period_sequence_and_date_order",
        "period_end strictly increases within each company",
        f"non_increasing_transitions={len(of_kind('non_increasing_period_end'))}",
        of_kind("non_increasing_period_end"),
    )
    report.add(
        "PASS" if not of_kind("irregular_period_spacing") else "WARNING",
        "fiscal_period_spacing",
        f"consecutive period ends are {MIN_QUARTER_GAP_DAYS}-{MAX_QUARTER_GAP_DAYS} days apart",
        f"irregular_gaps={len(of_kind('irregular_period_spacing'))}",
        of_kind("irregular_period_spacing"),
    )
    report.add(
        "PASS" if not of_kind("fiscal_quarter_label_jump") else "FAILURE",
        "fiscal_quarter_label_progression",
        "normally spaced consecutive periods advance Q1->Q2->Q3->Q4->Q1",
        f"label_jumps={len(of_kind('fiscal_quarter_label_jump'))}",
        of_kind("fiscal_quarter_label_jump"),
    )


def _validate_facts(
    report: DataQualityReport,
    facts: pd.DataFrame,
    p3: dict[str, pd.DataFrame],
) -> None:
    duplicate_count = int(facts.duplicated(FACT_KEY).sum())
    report.add(
        "PASS" if duplicate_count == 0 else "FAILURE",
        "financial_fact_natural_keys",
        "zero duplicate company-period-metric keys",
        f"duplicates={duplicate_count}",
    )
    required_fact_columns = [
        "value",
        "unit",
        "source_tag",
        "taxonomy_version",
        "source_adsh",
        "source_ddate",
        "source_qtrs",
        "calculation_method",
        "data_type",
    ]
    null_counts = facts[required_fact_columns].isna().sum()
    null_total = int(null_counts.sum())
    report.add(
        "PASS" if null_total == 0 else "FAILURE",
        "required_financial_fact_values_and_provenance",
        "no null required fact/provenance fields",
        f"null_cells={null_total}",
        null_counts[null_counts.gt(0)].to_dict(),
    )

    expected_types = facts["metric_code"].map({metric: metadata[0] for metric, metadata in METRIC_CATALOG.items()})
    type_mismatch = facts["data_type"].ne(expected_types) | facts["catalog_data_type"].ne(expected_types)
    mismatch_count = int(type_mismatch.sum())
    report.add(
        "PASS" if mismatch_count == 0 else "FAILURE",
        "flow_instant_metric_type_consistency",
        "metric catalog, financial_metrics, and fact data_type agree",
        f"mismatches={mismatch_count}",
        facts.loc[type_mismatch, ["cik", "metric_code", "data_type", "catalog_data_type"]]
        .head(20)
        .to_dict(orient="records"),
    )

    invalid_units = facts.loc[~facts["unit"].eq("USD")]
    report.add(
        "PASS" if invalid_units.empty else "WARNING",
        "normalized_monetary_units",
        "USD for current mapped monetary metrics",
        f"non_USD_rows={len(invalid_units)}",
        invalid_units[["cik", "metric_code", "unit"]].head(20).to_dict(orient="records"),
    )

    nonnegative_metrics = {"REVENUE", "CAPEX", "R_AND_D", "TOTAL_ASSETS", "TOTAL_LIABILITIES", "CASH"}
    unusual_negative = facts.loc[facts["metric_code"].isin(nonnegative_metrics) & facts["value"].lt(0)]
    report.add(
        "PASS" if unusual_negative.empty else "WARNING",
        "unexpected_negative_signs",
        "nonnegative totals/outflow concepts should not be negative absent issuer-specific evidence",
        f"negative_rows={len(unusual_negative)}",
        unusual_negative[["company", "cik", "fiscal_year", "fiscal_quarter", "metric_code", "value"]]
        .head(20)
        .to_dict(orient="records"),
    )
    permitted_negative = facts.loc[
        facts["metric_code"].isin({"OPERATING_INCOME", "NET_INCOME", "OPERATING_CASH_FLOW"}) & facts["value"].lt(0)
    ]
    report.add(
        "PASS",
        "negative_earnings_and_cash_flow_values",
        "negative operating/net income and OCF are permitted",
        f"negative_rows={len(permitted_negative)}",
    )

    q4_flow_rows = facts.loc[facts["data_type"].eq("FLOW") & facts["fiscal_quarter"].eq("Q4")]
    report.add(
        "EXPECTED SPARSITY" if q4_flow_rows.empty else "FAILURE",
        "q4_flow_values_not_synthesized",
        "Q4 flow facts remain absent until a validated annual-difference method exists",
        f"q4_flow_rows={len(q4_flow_rows)}",
    )

    expected_complete = p3["annual_trends"]["is_complete_fiscal_year_flow"].fillna(False)
    complete_rows = int(expected_complete.sum())
    full_values_without_quarters = p3["annual_trends"].loc[
        p3["annual_trends"]["data_type"].eq("FLOW")
        & p3["annual_trends"]["observed_flow_quarters"].lt(4)
        & p3["annual_trends"]["complete_fiscal_year_flow"].notna()
    ]
    report.add(
        "PASS" if complete_rows == 0 and full_values_without_quarters.empty else "FAILURE",
        "partial_annual_flows_not_marked_complete",
        "no complete annual flow total without four quarters",
        f"complete_rows={complete_rows}; partial_rows_with_complete_value={len(full_values_without_quarters)}",
    )


def _validate_sources(
    report: DataQualityReport,
    facts: pd.DataFrame,
    sources: pd.DataFrame,
    root: Path,
) -> None:
    submission_metadata = _load_submission_metadata(root, sources)
    source_groups = {
        (fact_id, role): group for (fact_id, role), group in sources.groupby(["financial_fact_id", "source_role"])
    }
    source_issues = []
    for row in facts.to_dict(orient="records"):
        fact_id = row["fact_id"]
        role = CURRENT_SOURCE_ROLE.get(row["calculation_method"])
        current = source_groups.get((fact_id, role), pd.DataFrame())
        prior = source_groups.get((fact_id, "prior_ytd"), pd.DataFrame())
        if len(current) != 1:
            source_issues.append(
                {
                    "fact_id": fact_id,
                    "metric": row["metric_code"],
                    "issue": "current source row count",
                    "count": len(current),
                }
            )
            continue
        current_row = current.iloc[0]
        issues = []
        for source_field, fact_field in (
            ("source_tag", "source_tag"),
            ("taxonomy_version", "taxonomy_version"),
            ("unit", "unit"),
            ("ddate", "source_ddate"),
            ("qtrs", "source_qtrs"),
        ):
            if _token(current_row[source_field]) != _token(row[fact_field]):
                issues.append(f"current {source_field} mismatch")
        if _decimal(current_row["value"]) != _decimal(row["source_value"]):
            issues.append("current source_value mismatch")
        source_adsh_tokens = str(row["source_adsh"]).split("|")
        if not source_adsh_tokens or source_adsh_tokens[0] != str(current_row["source_adsh"]):
            issues.append("current accession mismatch")
        if _token(current_row["ddate"]) != _token(row["period_end"]):
            issues.append("current source date differs from fiscal period end")
        issues.extend(
            _source_submission_issues(
                current_row,
                row,
                role or "",
                submission_metadata.get(str(current_row["source_adsh"])),
            )
        )

        if row["calculation_method"] == "reported_standalone":
            if role != "standalone" or int(current_row["qtrs"]) != 1:
                issues.append("standalone fact role/duration mismatch")
            if _decimal(row["value"]) != _decimal(current_row["value"]):
                issues.append("reported standalone differs from source fact")
        elif row["calculation_method"] == "reported_instant":
            if role != "instant" or int(current_row["qtrs"]) != 0:
                issues.append("instant fact role/duration mismatch")
            if _decimal(row["value"]) != _decimal(current_row["value"]):
                issues.append("reported instant differs from source fact")
        elif row["calculation_method"] == "ytd_difference":
            if len(prior) != 1:
                issues.append(f"prior YTD source row count={len(prior)}")
            else:
                prior_row = prior.iloc[0]
                qnum = int(str(row["fiscal_quarter"])[-1])
                if int(current_row["qtrs"]) != qnum or int(prior_row["qtrs"]) != qnum - 1:
                    issues.append("YTD source durations do not align with fiscal quarter")
                if _token(prior_row["ddate"]) >= _token(current_row["ddate"]):
                    issues.append("prior YTD source date is not earlier")
                issues.extend(
                    _source_submission_issues(
                        prior_row,
                        row,
                        "prior_ytd",
                        submission_metadata.get(str(prior_row["source_adsh"])),
                    )
                )
                for field_name in ("source_tag", "taxonomy_version", "unit"):
                    if _token(prior_row[field_name]) != _token(current_row[field_name]):
                        issues.append(f"YTD sources differ on {field_name}")
                if _decimal(prior_row["value"]) != _decimal(row["prior_source_value"]):
                    issues.append("prior source_value mismatch")
                if len(source_adsh_tokens) != 2 or source_adsh_tokens[1] != str(prior_row["source_adsh"]):
                    issues.append("prior accession mismatch")
                if _decimal(row["value"]) != _decimal(current_row["value"]) - _decimal(prior_row["value"]):
                    issues.append("normalized value does not equal current YTD minus prior YTD")
        else:
            issues.append(f"unknown calculation method {row['calculation_method']}")

        if not pd.isna(current_row["segments"]) or not pd.isna(current_row["coreg"]):
            issues.append("source is segmented or co-registrant")
        if issues:
            source_issues.append({"fact_id": fact_id, "metric": row["metric_code"], "issue": "; ".join(issues)})

    expected_source_rows = len(facts) + int(facts["calculation_method"].eq("ytd_difference").sum())
    report.add(
        "PASS" if len(sources) == expected_source_rows else "FAILURE",
        "source_fact_role_cardinality",
        f"one source row per direct fact plus one prior row per YTD difference ({expected_source_rows})",
        f"source_rows={len(sources)}",
    )
    report.source_reconciliation_mismatches = pd.DataFrame(source_issues, columns=SOURCE_RECONCILIATION_COLUMNS)
    report.add(
        "PASS" if not source_issues else "FAILURE",
        "normalized_source_and_ytd_arithmetic",
        "source tag/version/unit/date/duration/accessions and direct/YTD arithmetic reconcile",
        f"mismatched_facts={len(source_issues)}",
        source_issues[:20],
    )


def _load_submission_metadata(root: Path, sources: pd.DataFrame) -> dict[str, dict[str, Any]]:
    needed = set(sources["source_adsh"].dropna().astype(str))
    metadata: dict[str, dict[str, Any]] = {}
    for quarter_dir in get_quarter_directories(root):
        sub_path = quarter_dir / "sub.txt"
        if not sub_path.exists():
            continue
        submissions = pd.read_csv(
            sub_path,
            sep="\t",
            dtype={
                "adsh": "string",
                "cik": "string",
                "form": "string",
                "fy": "string",
                "fp": "string",
                "filed": "string",
            },
            usecols=["adsh", "cik", "form", "fy", "fp", "period", "filed"],
        )
        selected = submissions.loc[submissions["adsh"].isin(needed)]
        for row in selected.to_dict(orient="records"):
            metadata[str(row["adsh"])] = row
    return metadata


def _source_submission_issues(
    source: pd.Series,
    fact: dict[str, Any],
    source_role: str,
    submission: dict[str, Any] | None,
) -> list[str]:
    if submission is None:
        return [f"{source_role} source accession missing from SUB"]

    issues = []
    if _token(submission["cik"]) != _token(fact["cik"]):
        issues.append(f"{source_role} source CIK differs from normalized company")
    try:
        submission_fy = int(_token(submission["fy"]))
        normalized_fy = int(fact["fiscal_year"])
    except (TypeError, ValueError):
        submission_fy = normalized_fy = None
    if submission_fy != normalized_fy:
        issues.append(f"{source_role} source fiscal year differs from normalized fiscal year")

    quarter = str(fact["fiscal_quarter"])
    if source_role == "prior_ytd":
        expected_fp = f"Q{int(quarter[-1]) - 1}"
    elif quarter == "Q4":
        expected_fp = "FY"
    else:
        expected_fp = quarter
    if _token(submission["fp"]).upper() != expected_fp:
        issues.append(f"{source_role} source fiscal period is {submission['fp']}, expected {expected_fp}")

    expected_form_prefix = "10-K" if expected_fp == "FY" else "10-Q"
    if not str(submission["form"]).startswith(expected_form_prefix):
        issues.append(f"{source_role} source form is {submission['form']}, expected {expected_form_prefix}")
    if _token(submission["period"]) != _token(source["ddate"]):
        issues.append(f"{source_role} source NUM date differs from SUB period")
    return issues


RATIO_DEFINITIONS = {
    # column: (numerator metrics (minuend, subtrahend...), denominator metric, scale, unit-matched metrics)
    "free_cash_flow_margin_pct": (("OPERATING_CASH_FLOW", "CAPEX"), "REVENUE", Decimal(100)),
    "r_and_d_intensity_pct": (("R_AND_D",), "REVENUE", Decimal(100)),
    "capex_intensity_pct": (("CAPEX",), "REVENUE", Decimal(100)),
    "liabilities_to_assets_pct": (("TOTAL_LIABILITIES",), "TOTAL_ASSETS", Decimal(100)),
    "cash_to_liabilities_ratio": (("CASH",), "TOTAL_LIABILITIES", Decimal(1)),
}


def expected_ratios(metrics: Mapping[str, tuple[Decimal, str]]) -> dict[str, Decimal | None]:
    """Recompute the financial_ratios view for one company period from raw metric values.

    ``metrics`` maps metric_code -> (value, unit). Independent of the SQL: Decimal arithmetic,
    half-up rounding to 4 places like PostgreSQL ROUND(numeric, 4).
    """
    result: dict[str, Decimal | None] = {}
    ocf, capex = metrics.get("OPERATING_CASH_FLOW"), metrics.get("CAPEX")
    result["free_cash_flow"] = ocf[0] - capex[0] if ocf and capex and ocf[1] == capex[1] else None
    for column, (numerators, denominator, scale) in RATIO_DEFINITIONS.items():
        inputs = [metrics.get(code) for code in (*numerators, denominator)]
        if any(item is None for item in inputs) or len({unit for _value, unit in inputs}) != 1:
            result[column] = None
            continue
        values = [value for value, _unit in inputs]
        numerator = values[0] - sum(values[1:-1], Decimal(0))
        if values[-1] == 0:
            result[column] = None
            continue
        result[column] = (scale * numerator / values[-1]).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
    return result


def _validate_ratios(
    report: DataQualityReport, facts: pd.DataFrame, periods: pd.DataFrame, p3: dict[str, pd.DataFrame]
) -> None:
    ratios = p3.get("financial_ratios")
    if ratios is None:
        report.add("FAILURE", "financial_ratios_view", "financial_ratios view present", "missing")
        return
    by_period: dict[tuple[str, str], dict[str, tuple[Decimal, str]]] = {}
    for row in facts.to_dict(orient="records"):
        key = (str(row["cik"]), _token(row["period_end"]))
        by_period.setdefault(key, {})[row["metric_code"]] = (_decimal(row["value"]), str(row["unit"]))
    mismatches = []
    for row in ratios.to_dict(orient="records"):
        expected = expected_ratios(by_period.get((str(row["cik"]), _token(row["period_end"])), {}))
        for column, want in expected.items():
            actual = _maybe_decimal(row.get(column))
            if actual != want:
                mismatches.append(
                    {
                        "cik": row["cik"],
                        "period_end": _token(row["period_end"]),
                        "ratio": column,
                        "expected": str(want),
                        "actual": str(actual),
                    }
                )
    report.add(
        "PASS" if len(ratios) == len(periods) else "FAILURE",
        "financial_ratios_row_coverage",
        "one ratio row per fiscal period",
        f"ratio_rows={len(ratios)}; periods={len(periods)}",
    )
    report.add(
        "PASS" if not mismatches else "FAILURE",
        "financial_ratios_recomputed",
        "every ratio equals an independent Decimal recomputation from stored facts",
        f"mismatches={len(mismatches)}",
        mismatches[:20],
    )


def _validate_analytics(
    report: DataQualityReport,
    facts: pd.DataFrame,
    p3: dict[str, pd.DataFrame],
) -> None:
    kpis = p3["company_period_kpis"]
    margin_mismatches = []
    for row in kpis.to_dict(orient="records"):
        revenue = _maybe_decimal(row.get("revenue"))
        op = _maybe_decimal(row.get("operating_income"))
        net = _maybe_decimal(row.get("net_income"))
        for income, unit_column, margin_column in (
            (op, "operating_income_unit", "operating_margin_pct"),
            (net, "net_income_unit", "net_margin_pct"),
        ):
            same_unit = _token(row.get("revenue_unit")) == _token(row.get(unit_column))
            if revenue is None or income is None or revenue == 0 or not same_unit:
                expected = None
            else:
                expected = (Decimal(100) * income / revenue).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
            actual = _maybe_decimal(row.get(margin_column))
            if actual != expected:
                margin_mismatches.append(
                    {
                        "cik": row["cik"],
                        "fiscal_year": row["fiscal_year"],
                        "fiscal_quarter": row["fiscal_quarter"],
                        "metric": margin_column,
                        "expected": str(expected),
                        "actual": str(actual),
                    }
                )
    report.add(
        "PASS" if not margin_mismatches else "FAILURE",
        "p3_margin_formula_consistency",
        "SQL margin equals 100 * income / revenue to four decimal places when units match",
        f"mismatches={len(margin_mismatches)}",
        margin_mismatches[:20],
    )

    variance = p3["variance_inputs"]
    variance_mismatches = []
    for row in variance.to_dict(orient="records"):
        for prior_key, value_key, pct_key in (
            (
                "previous_fiscal_quarter_value",
                "variance_from_previous_quarter",
                "change_pct_of_previous_quarter_magnitude",
            ),
            ("same_fiscal_quarter_prior_year_value", "variance_from_prior_year", "change_pct_of_prior_year_magnitude"),
        ):
            current = _maybe_decimal(row.get("actual_value"))
            prior = _maybe_decimal(row.get(prior_key))
            expected_value = None if current is None or prior is None else current - prior
            expected_pct = None
            if current is not None and prior not in (None, Decimal(0)):
                expected_pct = (Decimal(100) * (current - prior) / abs(prior)).quantize(
                    Decimal("0.0001"), rounding=ROUND_HALF_UP
                )
            if _maybe_decimal(row.get(value_key)) != expected_value or _maybe_decimal(row.get(pct_key)) != expected_pct:
                variance_mismatches.append(
                    {
                        "cik": row["cik"],
                        "metric": row["metric_code"],
                        "field": value_key,
                        "expected": str(expected_value),
                        "actual": str(row.get(value_key)),
                    }
                )
                break
    report.add(
        "PASS" if not variance_mismatches else "FAILURE",
        "p3_variance_formula_consistency",
        "SQL variances and percent changes match actual minus baseline and documented denominator",
        f"mismatches={len(variance_mismatches)}",
        variance_mismatches[:20],
    )

    growth = p3["growth_analysis"]
    core_variance = variance.loc[variance["metric_code"].isin({"REVENUE", "OPERATING_INCOME", "NET_INCOME"})]
    growth_join = growth.merge(
        core_variance[
            [
                "cik",
                "fiscal_year",
                "fiscal_quarter",
                "period_end",
                "metric_code",
                "change_pct_of_previous_quarter_magnitude",
                "change_pct_of_prior_year_magnitude",
            ]
        ],
        on=FACT_KEY,
        how="outer",
        indicator=True,
        validate="one_to_one",
    )
    growth_mismatch = growth_join["_merge"].ne("both")
    for output_col, input_col in (
        ("qoq_growth_pct", "change_pct_of_previous_quarter_magnitude"),
        ("yoy_growth_pct", "change_pct_of_prior_year_magnitude"),
    ):
        growth_mismatch |= ~_series_values_equal(growth_join[output_col], growth_join[input_col])
    growth_mismatch_count = int(growth_mismatch.sum())
    report.add(
        "PASS" if growth_mismatch_count == 0 else "FAILURE",
        "p3_growth_matches_variance_inputs",
        "growth view values and NULL masks match variance view",
        f"mismatched_rows={growth_mismatch_count}",
    )

    annual = p3["annual_trends"]
    annual_invalid = annual.loc[
        annual["data_type"].eq("FLOW")
        & annual["complete_fiscal_year_flow"].notna()
        & annual["observed_flow_quarters"].lt(4)
    ]
    flow_q4 = facts.loc[facts["data_type"].eq("FLOW") & facts["fiscal_quarter"].eq("Q4")]
    invalid_count = len(annual_invalid) + len(flow_q4)
    report.add(
        "PASS" if invalid_count == 0 else "FAILURE",
        "no_partial_annual_or_q4_flow_synthesis",
        "Q4 flow absent and incomplete annual flow totals remain NULL",
        f"q4_flow_rows={len(flow_q4)}; partial_annual_complete_values={len(annual_invalid)}",
    )


def _validate_coverage(
    report: DataQualityReport,
    companies: pd.DataFrame,
    periods: pd.DataFrame,
    facts: pd.DataFrame,
    p3: dict[str, pd.DataFrame],
    universe: Mapping[str, str],
) -> None:
    company_periods = periods.groupby(["cik", "company"]).size().rename("expected_periods").reset_index()
    metric_grid = pd.MultiIndex.from_product(
        [companies["cik"].astype(str), sorted(METRIC_CODES)], names=["cik", "metric_code"]
    ).to_frame(index=False)
    company_metric = metric_grid.merge(company_periods, on="cik", how="left", validate="many_to_one").merge(
        facts.groupby(["cik", "metric_code"]).size().rename("observed_periods").reset_index(),
        on=["cik", "metric_code"],
        how="left",
        validate="one_to_one",
    )
    company_metric["observed_periods"] = company_metric["observed_periods"].fillna(0).astype(int)
    company_metric["missing_periods"] = company_metric["expected_periods"] - company_metric["observed_periods"]
    company_metric["coverage_pct"] = (
        100 * company_metric["observed_periods"] / company_metric["expected_periods"]
    ).round(2)
    company_metric["company"] = company_metric["cik"].map(universe)
    report.company_metric_coverage = company_metric[
        ["company", "cik", "metric_code", "expected_periods", "observed_periods", "missing_periods", "coverage_pct"]
    ].sort_values(["company", "metric_code"])

    period_denominators = periods.groupby("fiscal_quarter").size().rename("expected_periods").reset_index()
    quarter_grid = pd.MultiIndex.from_product(
        [sorted(periods["fiscal_quarter"].unique()), sorted(METRIC_CODES)],
        names=["fiscal_quarter", "metric_code"],
    ).to_frame(index=False)
    quarter_metric = quarter_grid.merge(period_denominators, on="fiscal_quarter", how="left")
    observed_by_quarter = (
        facts.groupby(["fiscal_quarter", "metric_code"]).size().rename("observed_periods").reset_index()
    )
    quarter_metric = quarter_metric.merge(
        observed_by_quarter, on=["fiscal_quarter", "metric_code"], how="left", validate="one_to_one"
    )
    quarter_metric["observed_periods"] = quarter_metric["observed_periods"].fillna(0).astype(int)
    quarter_metric["missing_periods"] = quarter_metric["expected_periods"] - quarter_metric["observed_periods"]
    quarter_metric["coverage_pct"] = (
        100 * quarter_metric["observed_periods"] / quarter_metric["expected_periods"]
    ).round(2)
    report.quarter_metric_coverage = quarter_metric.sort_values(["fiscal_quarter", "metric_code"])

    for metric_code, group in company_metric.groupby("metric_code"):
        missing = int(group["missing_periods"].sum())
        if missing:
            report.add(
                "EXPECTED SPARSITY",
                f"metric_coverage_{metric_code.lower()}",
                "coverage limited to facts present in the validated SEC mappings",
                f"observed={int(group['observed_periods'].sum())}; missing_combinations={missing}",
                group.loc[group["missing_periods"].gt(0), ["company", "observed_periods", "expected_periods"]].to_dict(
                    orient="records"
                ),
            )

    q4_periods = periods.loc[periods["fiscal_quarter"].eq("Q4")]
    q4_flow_expected_missing = len(q4_periods) * len(FLOW_METRICS)
    q4_flow_observed = int((facts["data_type"].eq("FLOW") & facts["fiscal_quarter"].eq("Q4")).sum())
    report.add(
        "EXPECTED SPARSITY" if q4_flow_observed == 0 else "FAILURE",
        "q4_flow_coverage",
        f"no synthesized Q4 flow values; {q4_flow_expected_missing} company-period/flow combinations unavailable",
        f"observed_q4_flow_facts={q4_flow_observed}",
    )
    annual_complete_count = int(p3["annual_trends"]["is_complete_fiscal_year_flow"].fillna(False).sum())
    report.add(
        "EXPECTED SPARSITY" if annual_complete_count == 0 else "WARNING",
        "complete_annual_flow_coverage",
        "partial annual flow sums remain labelled incomplete",
        f"complete_annual_flow_rows={annual_complete_count}",
    )


def _validate_p4_outputs(
    report: DataQualityReport,
    p3: dict[str, pd.DataFrame],
    output_dir: Path,
) -> None:
    expected_tables = build_kpi_outputs(p3).tables
    duplicate_keys = {
        "company_kpi_observations": ["cik", "fiscal_year", "fiscal_quarter", "period_end", "metric_code"],
        "company_period_kpis": PERIOD_KEY,
        "company_kpi_summary": ["cik", "metric_code"],
        "growth_analysis": FACT_KEY,
        "profitability_analysis": PERIOD_KEY,
        "cash_flow_analysis": FACT_KEY,
        "cash_position_analysis": FACT_KEY,
        "annual_trends": ["cik", "fiscal_year", "metric_code", "data_type", "unit"],
        "variance_inputs": FACT_KEY,
        "time_series_inputs": FACT_KEY + ["unit"],
        "financial_ratios": PERIOD_KEY,
    }
    checks = []
    for name, expected in expected_tables.items():
        path = output_dir / f"{name}.csv"
        if not path.is_file():
            checks.append(
                {
                    "output": name,
                    "status": "missing",
                    "expected_rows": len(expected),
                    "actual_rows": None,
                    "mismatches": None,
                    "duplicate_keys": None,
                    "missing_company": None,
                    "missing_period": None,
                }
            )
            report.add(
                "FAILURE",
                f"p4_output_{name}",
                "CSV exists and matches live P3-derived frame",
                "file missing",
                _display_path(path),
            )
            continue
        actual = pd.read_csv(path, dtype="string")
        keys = duplicate_keys[name]
        duplicate_count = int(actual.duplicated(keys).sum()) if set(keys).issubset(actual.columns) else len(actual)
        company_column = "company" if "company" in actual else None
        period_column = (
            "latest_period_end"
            if "latest_period_end" in actual
            else ("period_end" if "period_end" in actual else "fiscal_year")
        )
        missing_company = int(actual[company_column].isna().sum()) if company_column else len(actual)
        missing_period = int(actual[period_column].isna().sum()) if period_column in actual else len(actual)
        mismatch_count = _frame_mismatch_count(expected, actual, keys)
        checks.append(
            {
                "output": name,
                "status": "pass"
                if not (mismatch_count or duplicate_count or missing_company or missing_period)
                else "fail",
                "expected_rows": len(expected),
                "actual_rows": len(actual),
                "mismatches": mismatch_count,
                "duplicate_keys": duplicate_count,
                "missing_company": missing_company,
                "missing_period": missing_period,
            }
        )
        report.add(
            "PASS" if not (mismatch_count or duplicate_count or missing_company or missing_period) else "FAILURE",
            f"p4_output_{name}",
            f"{len(expected)} rows matching live P3-derived output with identifiers and unique keys",
            f"rows={len(actual)}; mismatches={mismatch_count}; duplicates={duplicate_count}; missing_company={missing_company}; missing_period={missing_period}",
            _display_path(path),
        )
    report.p4_output_checks = pd.DataFrame(checks)


def _display_path(path: Path) -> str:
    """Path as written into reports: relative to the project root, never a machine-specific prefix."""
    try:
        return path.resolve().relative_to(PROJECT_ROOT).as_posix()
    except ValueError:
        return path.name


def _frame_mismatch_count(expected: pd.DataFrame, actual: pd.DataFrame, keys: list[str]) -> int:
    row_count_difference = abs(len(expected) - len(actual))
    if not set(keys).issubset(expected.columns) or not set(keys).issubset(actual.columns):
        return 1
    expected_duplicates = int(expected.duplicated(keys).sum())
    actual_duplicates = int(actual.duplicated(keys).sum())
    if expected_duplicates or actual_duplicates:
        return row_count_difference + expected_duplicates + actual_duplicates
    expected_columns = set(expected.columns)
    actual_columns = set(actual.columns)
    if expected_columns != actual_columns:
        return len(expected_columns ^ actual_columns) + 1
    left = expected.copy()
    right = actual.copy()
    compare_columns = sorted(expected_columns - set(keys))
    for key in keys:
        left[key] = left[key].map(_key_token)
        right[key] = right[key].map(_key_token)
    merged = left.merge(
        right, on=keys, how="outer", suffixes=("_expected", "_actual"), indicator=True, validate="one_to_one"
    )
    mismatches = row_count_difference + int(merged["_merge"].ne("both").sum())
    for column in compare_columns:
        expected_values = merged[f"{column}_expected"]
        actual_values = merged[f"{column}_actual"]
        mismatches += sum(not _values_equal(a, b) for a, b in zip(expected_values, actual_values, strict=True))
    return mismatches


def _reconcile_raw_num(root: Path, sources: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, Any]]:
    raw_columns = [
        "source_adsh",
        "source_tag",
        "taxonomy_version",
        "ddate",
        "qtrs",
        "unit",
        "value",
        "segments",
        "coreg",
    ]
    distinct_sources = sources[raw_columns].drop_duplicates()
    expected: dict[tuple[str, ...], Decimal] = {}
    for row in distinct_sources.to_dict(orient="records"):
        key = _raw_source_key(row)
        value = _maybe_decimal(row["value"])
        if value is not None:
            expected[key] = value

    expected_accessions = {key[0] for key in expected}
    accession_dirs: dict[str, Path] = {}
    duplicated_submission_accessions: set[str] = set()
    for quarter_dir in get_quarter_directories(root):
        sub_path = quarter_dir / "sub.txt"
        if not sub_path.exists():
            continue
        submissions = pd.read_csv(sub_path, sep="\t", dtype={"adsh": "string"}, usecols=["adsh"])
        for accession in set(submissions["adsh"].dropna().astype(str)) & expected_accessions:
            if accession in accession_dirs:
                duplicated_submission_accessions.add(accession)
            accession_dirs[accession] = quarter_dir

    accessions_by_directory: dict[Path, set[str]] = {}
    for accession, quarter_dir in accession_dirs.items():
        accessions_by_directory.setdefault(quarter_dir, set()).add(accession)
    raw_values: dict[tuple[str, ...], Decimal] = {}
    raw_duplicates = 0
    for quarter_dir, accessions in accessions_by_directory.items():
        num_path = quarter_dir / "num.txt"
        if not num_path.exists():
            continue
        reader = pd.read_csv(
            num_path,
            sep="\t",
            dtype={
                column: "string"
                for column in ("adsh", "tag", "version", "ddate", "qtrs", "uom", "segments", "coreg", "value")
            },
            usecols=["adsh", "tag", "version", "ddate", "qtrs", "uom", "segments", "coreg", "value"],
            chunksize=250_000,
        )
        for chunk in reader:
            selected = chunk.loc[chunk["adsh"].isin(accessions)]
            for row in selected.to_dict(orient="records"):
                key = _raw_source_key(
                    {
                        "source_adsh": row["adsh"],
                        "source_tag": row["tag"],
                        "taxonomy_version": row["version"],
                        "ddate": row["ddate"],
                        "qtrs": row["qtrs"],
                        "unit": row["uom"],
                        "segments": row["segments"],
                        "coreg": row["coreg"],
                    }
                )
                if key not in expected:
                    continue
                if key in raw_values:
                    raw_duplicates += 1
                raw_values[key] = _maybe_decimal(row["value"])

    mismatches = []
    for key, expected_value in expected.items():
        if key not in raw_values:
            mismatches.append({"source_key": key, "issue": "persisted source row missing from downloaded NUM"})
        elif raw_values[key] != expected_value:
            mismatches.append(
                {
                    "source_key": key,
                    "issue": "raw NUM value differs from persisted source value",
                    "raw_value": str(raw_values[key]),
                    "persisted_value": str(expected_value),
                }
            )
    return pd.DataFrame(mismatches, columns=SOURCE_RECONCILIATION_COLUMNS), {
        "distinct_persisted_source_facts": len(expected),
        "matched_raw_source_facts": sum(key in raw_values for key in expected),
        "duplicate_submission_accessions": len(duplicated_submission_accessions),
        "duplicate_raw_rows": raw_duplicates,
    }


def _raw_source_key(row: dict[str, Any]) -> tuple[str, ...]:
    return (
        _token(row["source_adsh"]),
        _token(row["source_tag"]),
        _token(row["taxonomy_version"]),
        _token(row["ddate"]),
        _token(row["qtrs"]),
        _token(row["unit"]),
        _token(row.get("segments")),
        _token(row.get("coreg")),
    )


def _series_values_equal(left: pd.Series, right: pd.Series) -> pd.Series:
    return pd.Series(
        [_values_equal(a, b) for a, b in zip(left, right, strict=True)],
        index=left.index,
        dtype=bool,
    )


def _values_equal(left: Any, right: Any) -> bool:
    if _is_null(left) and _is_null(right):
        return True
    if _is_null(left) or _is_null(right):
        return False
    left_decimal = _maybe_decimal(left)
    right_decimal = _maybe_decimal(right)
    if left_decimal is not None and right_decimal is not None:
        return left_decimal == right_decimal
    return _key_token(left) == _key_token(right)


def _decimal(value: Any) -> Decimal:
    result = _maybe_decimal(value)
    if result is None:
        raise ValueError(f"Expected numeric data, got {value!r}")
    return result


def _maybe_decimal(value: Any) -> Decimal | None:
    if _is_null(value):
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _is_null(value: Any) -> bool:
    if value is None:
        return True
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


def _token(value: Any) -> str:
    if _is_null(value):
        return ""
    if isinstance(value, (date, datetime, pd.Timestamp)):
        return value.date().isoformat() if isinstance(value, (datetime, pd.Timestamp)) else value.isoformat()
    token = str(value).strip()
    if token.endswith(".0") and token[:-2].isdigit():
        token = token[:-2]
    if re.fullmatch(r"[0-9]{8}", token):
        try:
            return datetime.strptime(token, "%Y%m%d").date().isoformat()
        except ValueError:
            return token
    return token


def _key_token(value: Any) -> str | None:
    return None if _is_null(value) else _token(value)


def _format_details(value: Any) -> str:
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, default=str, sort_keys=True)
    except (TypeError, ValueError):
        return str(value)
